pub mod animation;
pub mod geometry;
pub mod mime;
use crate::{
    document::Error,
    table::{self, Format, extent, word},
};
use std::{
    collections::{BTreeMap, BTreeSet},
    ops::Range,
};

#[derive(Debug)]
pub struct Coordinate {
    pub offset: usize,
    pub matrix: [i16; 9],
    pub translation: [i32; 3],
    pub rotation: [i16; 3],
    pub parent: Option<usize>,
}

#[derive(Debug)]
pub struct Section {
    pub span: Range<usize>,
    pub code: u32,
    pub count: usize,
    pub scanned: bool,
}

impl Section {
    pub fn category(&self) -> Option<u8> {
        (!self.scanned && self.code >> 28 == 0).then_some((self.code >> 24) as u8)
    }
    pub fn driver(&self) -> u8 {
        (self.code >> 16) as u8
    }
}

#[derive(Debug)]
pub struct Primitive {
    pub offset: usize,
    pub header: Range<usize>,
    pub next: Option<usize>,
    pub sections: Vec<Section>,
}

#[derive(Debug)]
pub struct Model<'a> {
    pub original: &'a [u8],
    pub coordinates: Vec<Coordinate>,
    pub blocks: Vec<Vec<usize>>,
    pub primitives: BTreeMap<usize, Primitive>,
}

impl Model<'_> {
    pub fn coverage(&self, out: &mut impl std::io::Write) -> std::io::Result<()> {
        writeln!(
            out,
            "coverage=structural relocation=forbidden bytes={}",
            self.original.len()
        )?;
        for (index, chain) in self.blocks.iter().enumerate() {
            let role = if index == 0 {
                "pre"
            } else if index + 1 == self.blocks.len() {
                "post"
            } else {
                "coordinate"
            };
            let status = if chain.is_empty() {
                "empty"
            } else {
                "structural"
            };
            writeln!(
                out,
                "block={index} role={role} status={status} chain={chain:?}"
            )?;
        }
        let mut budget = 100_000usize;
        for primitive in self.primitives.values() {
            writeln!(
                out,
                "primitive={} header={:?} sections={}",
                primitive.offset,
                primitive.header,
                primitive.sections.len()
            )?;
            for (index, section) in primitive.sections.iter().enumerate() {
                write!(out, "  bytes={:?} count={} ", section.span, section.count)?;
                if section.scanned {
                    writeln!(out, "opaque scanned address={:#010x}", section.code)?;
                } else {
                    if section.count > budget {
                        write!(out, "opaque limit ")?;
                    } else {
                        budget -= section.count;
                        match self.polygons(primitive.offset, index) {
                            Ok(Some(polygons)) => {
                                if let (Some(a), Some(b)) = (polygons.first(), polygons.last()) {
                                    write!(
                                        out,
                                        "decoded polygons={}..{} ",
                                        a.span.start, b.span.end
                                    )?;
                                } else {
                                    write!(out, "empty ")?;
                                }
                            }
                            Ok(None) => match self.describe(primitive, section) {
                                Ok(Some(summary)) => write!(out, "{summary} ")?,
                                Ok(None) => write!(out, "opaque ")?,
                                Err(error) => write!(out, "invalid {error:?} ")?,
                            },
                            Err(error) => write!(out, "invalid {error:?} ")?,
                        }
                    }
                    writeln!(
                        out,
                        "developer={} category={} driver={:#04x} type={:#06x}",
                        section.code >> 28,
                        (section.code >> 24) & 15,
                        section.driver(),
                        section.code & 65535
                    )?;
                }
            }
        }
        Ok(())
    }

    fn describe(&self, primitive: &Primitive, section: &Section) -> Result<Option<String>, Error> {
        if let Some(tracks) = self.tracks(primitive, section)? {
            let count = tracks.iter().map(|track| track.keys.len()).sum::<usize>();
            return Ok(Some(format!(
                "decoded tracks={} keys={count}",
                tracks.len()
            )));
        }
        if let Some(morph) = self.morph(primitive, section)? {
            return Ok(Some(format!(
                "decoded MIMe={} differences={} resets={}",
                morph.id,
                morph.differences.len(),
                morph.resets.len()
            )));
        }
        if let Some(images) = self.images(primitive, section)? {
            return Ok(Some(format!("decoded transfers={}", images.len())));
        }
        let mut budget = 100000;
        let mut shared = geometry::Shared::default();
        if shared.update(self.original, primitive, section, 0, &mut budget)? {
            return Ok(Some(format!("decoded shared vectors={}", 100000 - budget)));
        }
        Ok(None)
    }

    pub fn copy_original(&self, destination_offset: usize) -> Result<&[u8], Error> {
        if destination_offset != 0 {
            return Err(invalid(destination_offset, "opaque HMD relocation"));
        }
        Ok(self.original)
    }
}

fn invalid(offset: usize, field: &'static str) -> Error {
    Error::Invalid { offset, field }
}

fn address(bytes: &[u8], slot: usize) -> Result<usize, Error> {
    let offset = word(bytes, slot)?
        .checked_mul(4)
        .ok_or(Error::Overflow { offset: slot })?;
    if offset >= bytes.len() {
        return Err(invalid(slot, "HMD word address"));
    }
    Ok(offset)
}

fn coords(bytes: &[u8], start: usize, n: usize) -> Result<Vec<Coordinate>, Error> {
    let span = extent(bytes, start, n, 80)?;
    let mut nodes = Vec::with_capacity(n);
    for offset in span.clone().step_by(80) {
        let shorts = |at: usize| i16::from_le_bytes([bytes[offset + at], bytes[offset + at + 1]]);
        let target = address(bytes, offset + 76)?;
        let parent = if target == 0 {
            None
        } else if span.contains(&target) && (target - start).is_multiple_of(80) {
            Some((target - start) / 80)
        } else {
            return Err(invalid(offset + 76, "HMD parent address"));
        };
        nodes.push(Coordinate {
            offset,
            parent,
            matrix: std::array::from_fn(|i| shorts(4 + 2 * i)),
            translation: [
                word(bytes, offset + 24)? as i32,
                word(bytes, offset + 28)? as i32,
                word(bytes, offset + 32)? as i32,
            ],
            rotation: std::array::from_fn(|i| shorts(68 + 2 * i)),
        });
    }
    let mut done = BTreeSet::new();
    for i in 0..nodes.len() {
        let mut node = Some(i);
        let mut path = BTreeSet::new();
        while let Some(index) = node {
            if done.contains(&index) {
                break;
            }
            if !path.insert(index) {
                return Err(invalid(nodes[index].offset + 76, "HMD coordinate cycle"));
            }
            node = nodes[index].parent;
        }
        done.extend(path);
    }
    Ok(nodes)
}

fn primitive(
    data: &[u8],
    offset: usize,
    min: usize,
    budget: &mut usize,
) -> Result<Primitive, Error> {
    if offset < min {
        return Err(invalid(offset, "primitive overlaps coordinates"));
    }
    extent(data, offset, 3, 4)?;
    let next = if word(data, offset)? == 0xffff_ffff {
        None
    } else {
        Some(address(data, offset)?)
    };
    let head = address(data, offset + 4)?;
    if head < min {
        return Err(invalid(offset + 4, "primitive header"));
    }
    let header = extent(data, head + 4, word(data, head)?, 4)?;
    let field = word(data, offset + 8)?;
    if field & 0x8000_0000 == 0 {
        return Err(invalid(offset + 8, "mapped primitive pointers"));
    }
    let count = field & 0x7fff_ffff;
    *budget = budget
        .checked_sub(count + 1)
        .ok_or(Error::Limit { maximum: 100_000 })?;
    let mut cursor = offset + 12;
    let mut sections = Vec::new();
    for _ in 0..count {
        let code = word(data, cursor)? as u32;
        let descriptor = word(data, cursor + 4)?;
        let words = descriptor & 0x7fff;
        if words == 0 {
            return Err(invalid(cursor + 4, "empty HMD section"));
        }
        let end = extent(data, cursor + 4, words, 4)?.end;
        sections.push(Section {
            span: cursor..end,
            code,
            count: (descriptor >> 16) & 0x7fff,
            scanned: descriptor & 0x8000_0000 == 0,
        });
        cursor = end;
    }
    Ok(Primitive {
        offset,
        header,
        next,
        sections,
    })
}

pub fn decode(bytes: &[u8]) -> Result<Model<'_>, Error> {
    let layout = table::inspect(bytes)?;
    if layout.format != Format::Hmd {
        return Err(invalid(0, "HMD"));
    }
    if word(bytes, 4)? != 0 {
        return Err(invalid(4, "mapped HMD needs relocation"));
    }
    let n = word(bytes, layout.table.end)?;
    if n != layout.table.len() / 4 - 2 {
        return Err(invalid(layout.table.end, "coordinate count"));
    }
    let first = layout.table.end + 4;
    let coordinates = coords(bytes, first, n)?;
    let min = first + 80 * n;
    if address(bytes, 8)? < min {
        return Err(invalid(8, "primitive header overlaps coordinates"));
    }
    let mut blocks = Vec::new();
    let mut primitives = BTreeMap::new();
    let mut budget = 100_000usize;
    let mut visits = 0;
    for slot in layout.table.step_by(4) {
        let mut chain = Vec::new();
        let mut seen = BTreeSet::new();
        let mut pointer = address(bytes, slot)?;
        while pointer != 0 {
            visits += 1;
            if visits > 100_000 {
                return Err(Error::Limit { maximum: 100_000 });
            }
            if !seen.insert(pointer) {
                return Err(invalid(pointer, "HMD primitive cycle"));
            }
            if let std::collections::btree_map::Entry::Vacant(e) = primitives.entry(pointer) {
                e.insert(primitive(bytes, pointer, min, &mut budget)?);
            }
            chain.push(pointer);
            let Some(next) = primitives[&pointer].next else {
                break;
            };
            if next == 0 {
                return Err(invalid(pointer, "null next primitive"));
            }
            pointer = next;
        }
        blocks.push(chain);
    }
    Ok(Model {
        original: bytes,
        coordinates,
        blocks,
        primitives,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    fn fixture() -> Vec<u8> {
        let mut words = vec![80u32, 0, 49, 4, 50, 50, 0, 50, 2];
        words.resize(49, 0);
        words[48] = 9;
        words[15] = (-123i32) as u32;
        words.extend([
            0,
            0xffff_ffff,
            49,
            0x8000_0001,
            0x0f00_0000,
            0x8001_0002,
            0x1234,
        ]);
        words.into_iter().flat_map(u32::to_le_bytes).collect()
    }
    #[test]
    fn sharing_and_cycles() {
        let mut bytes = fixture();
        let model = decode(&bytes).unwrap();
        assert_eq!(model.copy_original(0).unwrap(), bytes);
        assert!(model.copy_original(4).is_err());
        let mut out = Vec::new();
        model.coverage(&mut out).unwrap();
        let report = String::from_utf8(out).unwrap();
        assert_eq!(report.matches("block=").count(), 4);
        assert_eq!(report.matches("category=15 driver=0x00").count(), 1);
        assert!(report.contains("role=coordinate status=empty"));
        assert!(report.contains("relocation=forbidden"));
        assert_eq!(model.coordinates[1].parent, Some(0));
        assert_eq!(model.coordinates[0].translation[0], -123);
        assert_eq!(model.blocks, [vec![200], vec![200], vec![], vec![200]]);
        assert_eq!(model.primitives.len(), 1);
        assert_eq!(model.primitives[&200].sections[0].span, 212..224);
        for end in 0..bytes.len() {
            assert!(decode(&bytes[..end]).is_err())
        }
        bytes[112] = 29;
        assert_eq!(
            decode(&bytes).unwrap_err(),
            invalid(112, "HMD coordinate cycle")
        );
        bytes[112] = 0;
        bytes[200..204].copy_from_slice(&50u32.to_le_bytes());
        assert_eq!(
            decode(&bytes).unwrap_err(),
            invalid(200, "HMD primitive cycle")
        );
    }
}
