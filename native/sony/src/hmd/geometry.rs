use super::{Error, Model, Primitive, Section, extent, invalid, word};
use std::ops::Range;

#[derive(Debug, PartialEq, Eq)]
pub struct Vector {
    pub index: u16,
    pub offset: usize,
    pub xyz: [i16; 3],
}

#[derive(Debug)]
pub struct Polygon {
    pub span: Range<usize>,
    pub colors: Vec<[u8; 4]>,
    pub texture: Vec<[u8; 4]>,
    pub vertices: Vec<Vector>,
    pub normals: Vec<Vector>,
}

fn stream(bytes: &[u8], primitive: &Primitive, index: usize) -> Result<usize, Error> {
    let at = primitive.header.start + 4 * index;
    if !primitive.header.contains(&at) {
        return Err(invalid(at, "missing HMD stream"));
    }
    let address = word(bytes, at)? & 0x7fff_ffff;
    if address == 0 || address >= bytes.len() / 4 {
        return Err(invalid(at, "HMD stream address"));
    }
    Ok(address * 4)
}

fn vector(bytes: &[u8], base: usize, index: u16) -> Result<Vector, Error> {
    let offset = extent(bytes, base, usize::from(index), 8)?.end;
    let raw = &bytes[extent(bytes, offset, 1, 8)?];
    Ok(Vector {
        index,
        offset,
        xyz: [0, 2, 4].map(|i| i16::from_le_bytes([raw[i], raw[i + 1]])),
    })
}

struct Reader<'a> {
    bytes: &'a [u8],
    cursor: usize,
}
impl Reader<'_> {
    fn take<const N: usize>(&mut self) -> Result<[u8; N], Error> {
        let range = extent(self.bytes, self.cursor, 1, N)?;
        self.cursor = range.end;
        Ok(self.bytes[range].try_into().unwrap())
    }
    fn index(&mut self) -> Result<u16, Error> {
        Ok(u16::from_le_bytes(self.take()?))
    }
}

fn lit(
    reader: &mut Reader<'_>,
    kind: u16,
    vertices: usize,
    normals: usize,
) -> Result<Polygon, Error> {
    let start = reader.cursor;
    let n = if kind & 0x38 == 8 { 3 } else { 4 };
    let textured = kind & 1 != 0;
    let smooth = kind & 4 != 0;
    let colors = if kind & 2 != 0 {
        n
    } else {
        usize::from(!textured)
    };
    let mut poly = Polygon {
        span: start..start,
        colors: Vec::new(),
        texture: Vec::new(),
        vertices: Vec::new(),
        normals: Vec::new(),
    };
    for _ in 0..colors {
        poly.colors.push(reader.take()?);
    }
    if textured {
        for _ in 0..n {
            poly.texture.push(reader.take()?);
        }
    }
    let packed = |i: usize| u16::from_le_bytes([poly.texture[i][2], poly.texture[i][3]]);
    for i in 0..n {
        if i == 0 || smooth {
            let id = if i == 0 && n == 4 && textured {
                packed(if smooth { 2 } else { 3 })
            } else {
                reader.index()?
            };
            poly.normals.push(vector(reader.bytes, normals, id)?);
        }
        let id = if i == 0 && n == 4 && textured && smooth {
            packed(3)
        } else {
            reader.index()?
        };
        poly.vertices.push(vector(reader.bytes, vertices, id)?);
    }
    if reader.cursor % 4 == 2 {
        reader.index()?;
    }
    poly.span.end = reader.cursor;
    Ok(poly)
}

fn supported(section: &Section) -> bool {
    let kind = section.code as u16;
    matches!(section.category(), Some(0 | 1))
        && section.driver() & !0x32 == 0
        && kind & !0x3f == 0
        && matches!(kind & 0x38, 8 | 16)
}

impl Model<'_> {
    pub fn private_polygons(
        &self,
        offset: usize,
        index: usize,
    ) -> Result<Option<Vec<Polygon>>, Error> {
        if self
            .primitives
            .get(&offset)
            .and_then(|p| p.sections.get(index))
            .is_some_and(|s| s.category() == Some(1))
        {
            return Ok(None);
        }
        self.polygons(offset, index)
    }

    pub fn polygons(&self, offset: usize, index: usize) -> Result<Option<Vec<Polygon>>, Error> {
        let primitive = self
            .primitives
            .get(&offset)
            .ok_or(invalid(offset, "primitive"))?;
        let section = primitive
            .sections
            .get(index)
            .ok_or(invalid(offset, "section"))?;
        if !supported(section) {
            return Ok(None);
        }
        if section.span.len() != 12 {
            return Err(invalid(section.span.start, "polygon index size"));
        }
        let bytes = self.original;
        let base = stream(bytes, primitive, 0)?;
        let shared = section.category() == Some(1);
        let v = stream(bytes, primitive, if shared { 2 } else { 1 })?;
        let n = stream(bytes, primitive, if shared { 4 } else { 2 })?;
        if base == v || base == n || v == n {
            return Err(invalid(base, "aliased polygon and vector streams"));
        }
        let end = |start: usize| {
            [base, v, n]
                .into_iter()
                .filter(|&x| x > start)
                .min()
                .unwrap_or(bytes.len())
        };
        let cursor = extent(
            bytes,
            base,
            word(bytes, section.span.start + 8)? & 0xffffff,
            4,
        )?
        .end;
        let mut reader = Reader { bytes, cursor };
        let mut records = Vec::new();
        for _ in 0..section.count {
            let poly = lit(&mut reader, section.code as u16, v, n)?;
            if poly.span.end > end(base)
                || poly.vertices.iter().any(|x| x.offset + 8 > end(v))
                || poly.normals.iter().any(|x| x.offset + 8 > end(n))
            {
                return Err(invalid(poly.span.start, "polygon stream boundary"));
            }
            records.push(poly);
        }
        Ok(Some(records))
    }
}

#[cfg(test)]
mod tests {
    use super::super::decode;
    #[test]
    fn textured_triangle() {
        let mut data: Vec<u8> = [80u32, 0, 28, 3, 0, 32, 0, 1]
            .into_iter()
            .flat_map(u32::to_le_bytes)
            .collect();
        data.resize(112, 0);
        data.extend(
            [3u32, 38, 43, 49, u32::MAX, 28, 0x80000001, 9, 0x80010002, 0]
                .into_iter()
                .flat_map(u32::to_le_bytes),
        );
        data.extend([1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 0, 0, 0, 0, 2, 0, 1, 0, 0, 0]);
        data.resize(188, 0);
        data.extend([255, 255, 2, 0, 3, 0, 0, 0, 0, 0, 0, 0, 0, 16, 0, 0]);
        let model = decode(&data).unwrap();
        let mut report = Vec::new();
        model.coverage(&mut report).unwrap();
        assert!(
            String::from_utf8(report)
                .unwrap()
                .contains("decoded polygons=152..172")
        );
        let polys = model.private_polygons(128, 0).unwrap().unwrap();
        let poly = &polys[0];
        assert_eq!(poly.span, 152..172);
        assert_eq!(poly.vertices[0].xyz, [-1, 2, 3]);
        assert_eq!(poly.normals[0].xyz, [0, 0, 4096]);
        assert_eq!(poly.texture[1], [5, 6, 7, 8]);
        data[166] = 3;
        assert!(decode(&data).unwrap().private_polygons(128, 0).is_err());
        data[140] = 0x19;
        assert!(
            decode(&data)
                .unwrap()
                .private_polygons(128, 0)
                .unwrap()
                .is_none()
        );
    }
}

#[derive(Debug, PartialEq, Eq)]
pub struct Transfer {
    pub rect: [u16; 4],
    pub pixels: Range<usize>,
    pub palette: bool,
}

#[derive(Default)]
pub struct Shared {
    slots: std::collections::BTreeMap<(bool, usize), (usize, usize, u16)>,
}

impl Shared {
    pub fn update(
        &mut self,
        data: &[u8],
        primitive: &Primitive,
        section: &Section,
        block: usize,
        budget: &mut usize,
    ) -> Result<bool, Error> {
        if section.category() != Some(1) || section.code as u16 != 0 || section.driver() & !128 != 0
        {
            return Ok(false);
        }
        if section.span.len() != 32 {
            return Err(invalid(section.span.start, "HMD shared table length"));
        }
        for (normal, at, source, dest) in [
            (false, section.span.start + 8, 1, 2),
            (true, section.span.start + 20, 3, 4),
        ] {
            let count = word(data, at)?;
            if count == 0 {
                continue;
            }
            *budget = budget
                .checked_sub(count)
                .ok_or(Error::Limit { maximum: 100000 })?;
            let src = word(data, at + 4)?;
            let dst = word(data, at + 8)?;
            if src + count > 65536 || dst + count > 65536 {
                return Err(invalid(at, "shared index range"));
            }
            let original = stream(data, primitive, source)?;
            let calculated = stream(data, primitive, dest)?;
            extent(data, original, src + count, 8)?;
            extent(data, calculated, dst + count, 8)?;
            for i in 0..count {
                self.slots.insert(
                    (normal, calculated + 8 * (dst + i)),
                    (block, original, (src + i) as u16),
                );
            }
        }
        Ok(true)
    }

    pub fn resolve(
        &self,
        data: &[u8],
        calculated: &Vector,
        normal: bool,
    ) -> Result<(usize, Vector), Error> {
        let &(block, source, index) = self
            .slots
            .get(&(normal, calculated.offset))
            .ok_or(invalid(calculated.offset, "unbound shared vector"))?;
        Ok((block, vector(data, source, index)?))
    }
}

impl Model<'_> {
    pub fn images(
        &self,
        prim: &Primitive,
        section: &Section,
    ) -> Result<Option<Vec<Transfer>>, Error> {
        if section.category() != Some(2) || section.driver() != 0 || section.code as u16 > 1 {
            return Ok(None);
        }
        let data = self.original;
        let parts = 1 + (section.code & 1) as usize;
        if section.span.len() != 8 + 12 * parts * section.count {
            return Err(invalid(section.span.start, "image record length"));
        }
        let mut result = Vec::new();
        for (i, at) in (section.span.start + 8..section.span.end)
            .step_by(12)
            .enumerate()
        {
            let slot = i % parts;
            let mut reader = Reader {
                bytes: data,
                cursor: at,
            };
            let (x, y, w, h) = (
                reader.index()?,
                reader.index()?,
                reader.index()?,
                reader.index()?,
            );
            if w == 0
                || h == 0
                || u32::from(x) + u32::from(w) > 1024
                || u32::from(y) + u32::from(h) > 512
            {
                return Err(invalid(at, "HMD upload bounds"));
            }
            let offset = extent(data, stream(data, prim, slot)?, word(data, at + 8)?, 4)?.end;
            result.push(Transfer {
                rect: [x, y, w, h],
                pixels: extent(data, offset, usize::from(w) * usize::from(h), 2)?,
                palette: slot == 1,
            });
        }
        Ok(Some(result))
    }
}
