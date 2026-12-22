use crate::{
    document::Error,
    table::{self, Format, word},
};
use std::ops::Range;

#[derive(Debug)]
pub struct Object<'a> {
    pub scale: i32,
    pub vertices: &'a [[u8; 8]],
    pub normals: &'a [[u8; 8]],
    pub primitives: Vec<Primitive<'a>>,
}

#[derive(Debug)]
pub struct Primitive<'a> {
    pub span: Range<usize>,
    pub mode: u8,
    pub flags: u8,
    pub body: Body<'a>,
}

#[derive(Debug)]
pub enum Body<'a> {
    Polygon {
        vertices: Vec<u16>,
        normals: Vec<u16>,
        colors: &'a [[u8; 4]],
        texture: &'a [[u8; 4]],
    },
    Line {
        vertices: [u16; 2],
        colors: &'a [[u8; 4]],
    },
    Sprite {
        size: Option<u8>,
        vertex: u16,
        page: u16,
        uv: [u8; 2],
        clut: u16,
        dimensions: [u16; 2],
    },
    Unknown(&'a [u8]),
}

pub fn vector(bytes: &[u8; 8]) -> [i16; 3] {
    std::array::from_fn(|i| i16::from_le_bytes([bytes[2 * i], bytes[2 * i + 1]]))
}

fn primitive(data: &[u8], span: Range<usize>, v: usize, n: usize) -> Result<Primitive<'_>, Error> {
    let raw = &data[span.clone()];
    let (out, flags, mode) = (usize::from(raw[0]), raw[2], raw[3]);
    let payload = &raw[4..];
    let smooth = mode & 16 != 0;
    let error = |field| Error::Invalid {
        offset: span.start,
        field,
    };
    let check = |id: u16, max: usize| {
        if usize::from(id) < max {
            Ok(id)
        } else {
            Err(error("TMD index"))
        }
    };
    let body = match mode & 0xe0 {
        0x20 if flags & !7 == 0 => {
            let k = if mode & 8 != 0 { 4 } else { 3 };
            let uv = if mode & 4 != 0 { k } else { 0 };
            let unlit = flags & 1 != 0;
            let normals = if unlit {
                0
            } else if smooth {
                k
            } else {
                1
            };
            let colors = if flags & 4 != 0 || (unlit && smooth) {
                k
            } else if uv == 0 || unlit {
                1
            } else {
                0
            };
            let units: usize = k + normals;
            if out != k + uv + if smooth { k } else { 1 }
                || payload.len() != 4 * (uv + colors + units.div_ceil(2))
            {
                return Err(error("TMD polygon length"));
            }
            let (texture, tail) = payload.split_at(4 * uv);
            let (rgb, ids) = tail.split_at(4 * colors);
            let mut vertices = Vec::new();
            let mut normal_ids = Vec::new();
            for (i, pair) in ids.as_chunks::<2>().0.iter().take(units).enumerate() {
                let id = u16::from_le_bytes(*pair);
                if normals > 0 && (i == 0 || (smooth && i % 2 == 0)) {
                    normal_ids.push(check(id, n)?);
                } else {
                    vertices.push(check(id, v)?);
                }
            }
            Body::Polygon {
                vertices,
                normals: normal_ids,
                colors: rgb.as_chunks().0,
                texture: texture.as_chunks().0,
            }
        }
        0x40 if mode & 13 == 0 && flags == 1 => {
            let colors = 1 + usize::from(smooth);
            if out != colors + 2 || payload.len() != 4 * (colors + 1) {
                return Err(error("TMD line length"));
            }
            let (rgb, ids) = payload.split_at(4 * colors);
            let ids = ids.as_chunks::<2>().0;
            Body::Line {
                vertices: [
                    check(u16::from_le_bytes(ids[0]), v)?,
                    check(u16::from_le_bytes(ids[1]), v)?,
                ],
                colors: rgb.as_chunks().0,
            }
        }
        0x60 if mode & 5 == 4 => {
            let size = [None, Some(1), Some(8), Some(16)][usize::from(mode >> 3 & 3)];
            if payload.len() != 8 + 4 * usize::from(size.is_none())
                || out != 3 + usize::from(size.is_none())
            {
                return Err(error("TMD sprite length"));
            }
            let get = |i: usize| u16::from_le_bytes([payload[i], payload[i + 1]]);
            Body::Sprite {
                size,
                vertex: check(get(0), v)?,
                page: get(2),
                uv: [payload[4], payload[5]],
                clut: get(6),
                dimensions: size.map_or_else(|| [get(8), get(10)], |k| [u16::from(k); 2]),
            }
        }
        _ => Body::Unknown(payload),
    };
    Ok(Primitive {
        span,
        mode,
        flags,
        body,
    })
}

pub fn decode(data: &[u8]) -> Result<Vec<Object<'_>>, Error> {
    let layout = table::inspect(data)?;
    if layout.format != Format::Tmd {
        return Err(Error::Invalid {
            offset: 0,
            field: "TMD",
        });
    }
    let mut objects = Vec::new();
    let mut records = layout.records.into_iter();
    for slot in layout.table.step_by(28) {
        let mut pool = |pos| -> Result<&[[u8; 8]], Error> {
            if word(data, pos)? == 0 {
                return Ok(&[]);
            }
            let span = records.next().ok_or(Error::Invalid {
                offset: pos,
                field: "pool",
            })?;
            Ok(data[span].as_chunks().0)
        };
        let vertices = pool(slot + 4)?;
        let normals = pool(slot + 12)?;
        let scale = word(data, slot + 24)? as i32;
        let primitives = records
            .by_ref()
            .take(word(data, slot + 20)?)
            .map(|span| primitive(data, span, vertices.len(), normals.len()))
            .collect::<Result<_, _>>()?;
        objects.push(Object {
            vertices,
            normals,
            scale,
            primitives,
        });
    }
    Ok(objects)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn mixed_packets() {
        let mut data: Vec<u8> = [65u32, 0, 1, 28, 3, 52, 1, 60, 4, u32::MAX]
            .into_iter()
            .flat_map(u32::to_le_bytes)
            .collect();
        data.resize(72, 0);
        data[68..70].copy_from_slice(&(-4096i16).to_le_bytes());
        data.extend([4, 3, 0, 32, 255, 0, 0, 32, 0, 0, 0, 0, 2, 0, 1, 0]);
        data.extend([
            7, 6, 1, 37, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 0, 0, 128, 128, 128, 0, 0, 0, 1, 0, 2, 0,
            0, 0,
        ]);
        data.extend([3, 2, 1, 64, 255, 255, 255, 64, 1, 0, 2, 0]);
        data.extend([3, 2, 1, 116, 0, 0, 0, 0, 1, 2, 3, 4]);
        let objects = decode(&data).unwrap();
        let obj = &objects[0];
        assert_eq!(obj.scale, -1);
        assert_eq!(vector(&obj.normals[0]), [0, 0, -4096]);
        let Body::Polygon {
            vertices, normals, ..
        } = &obj.primitives[0].body
        else {
            panic!()
        };
        assert_eq!(vertices, &[0, 2, 1]);
        assert_eq!(normals, &[0]);
        let Body::Polygon {
            texture, normals, ..
        } = &obj.primitives[1].body
        else {
            panic!()
        };
        assert!(normals.is_empty());
        assert_eq!(texture[1], [5, 6, 7, 8]);
        assert!(matches!(
            obj.primitives[2].body,
            Body::Line {
                vertices: [1, 2],
                ..
            }
        ));
        assert!(matches!(
            obj.primitives[3].body,
            Body::Sprite {
                size: Some(8),
                vertex: 0,
                uv: [1, 2],
                clut: 0x403,
                dimensions: [8, 8],
                ..
            }
        ));
        data[84] = 3;
        assert!(decode(&data).is_err());
        data[84] = 2;
        data[4] = 1;
        assert!(decode(&data).is_err());
    }
}
