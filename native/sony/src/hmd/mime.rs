use super::{Error, Model, Primitive, Section, extent, invalid, word};
use std::ops::Range;

#[derive(Debug, PartialEq, Eq)]
pub struct Difference {
    pub slot: u8,
    pub weight: Option<i32>,
    pub targets: Range<usize>,
    pub vectors: Range<usize>,
}

#[derive(Debug, PartialEq, Eq)]
pub struct Reset {
    pub targets: Range<usize>,
    pub originals: Range<usize>,
    pub changed: usize,
}

#[derive(Debug, PartialEq, Eq)]
pub struct Morph {
    pub id: u16,
    pub normal: bool,
    pub differences: Vec<Difference>,
    pub resets: Vec<Reset>,
    pub links: Vec<usize>,
}

fn relative(data: &[u8], base: usize, field: usize) -> Result<usize, Error> {
    Ok(extent(data, base, word(data, field)?, 4)?.end)
}

fn pointer(data: &[u8], at: usize) -> Result<usize, Error> {
    let a = word(data, at)? & 0x7fff_ffff;
    if a == 0 || a >= data.len() / 4 {
        return Err(invalid(at, "missing MIMe stream"));
    }
    Ok(a * 4)
}

fn targets(data: &[u8], base: usize, idx: usize, n: usize) -> Result<Range<usize>, Error> {
    let first = extent(data, base, idx, 8)?.end;
    if n == 0 || idx + n > 65536 {
        return Err(invalid(first, "MIMe range"));
    }
    extent(data, first, n, 8)
}

struct Streams<'a> {
    bytes: &'a [u8],
    diff: usize,
    base: usize,
    original: usize,
    keys: usize,
    weights: Option<usize>,
}

impl Streams<'_> {
    fn reset(&self, morph: &mut Morph, at: usize, count: usize) -> Result<(), Error> {
        let data = self.bytes;
        for p in extent(data, at + 4, count, 12)?.step_by(12) {
            let n = word(data, p + 8)? >> 16;
            morph.resets.push(Reset {
                targets: targets(data, self.base, word(data, p)?, n)?,
                originals: targets(data, self.original, word(data, p + 4)?, n)?,
                changed: p + 8,
            });
        }
        Ok(())
    }

    fn difference(
        &self,
        morph: &mut Morph,
        at: usize,
        count: usize,
        links: usize,
    ) -> Result<(), Error> {
        let data = self.bytes;
        let flags = word(data, at + 4)? as u32;
        if count != flags.count_ones() as usize || (flags as u64) >> self.keys != 0 {
            return Err(invalid(at + 4, "MIMe key mask"));
        }
        let table = extent(data, at + 8, count + links, 4)?;
        let slots = (0..32u8).filter(|i| flags & (1 << i) != 0);
        for (slot, ptr) in slots.zip(table.step_by(4)) {
            let p = relative(data, at, ptr)?;
            let n = word(data, p + 4)? >> 16;
            let weight = self
                .weights
                .map(|start| word(data, start + usize::from(slot) * 4).map(|x| x as i32))
                .transpose()?;
            morph.differences.push(Difference {
                slot,
                weight,
                targets: targets(data, self.base, word(data, p)?, n)?,
                vectors: extent(data, p + 8, n, 8)?,
            });
        }
        for p in extent(data, at + 8 + count * 4, links, 4)?.step_by(4) {
            let changed = relative(data, self.diff, p)?;
            word(data, changed)?;
            morph.links.push(changed);
        }
        Ok(())
    }
}

impl Model<'_> {
    pub fn morph(&self, primitive: &Primitive, section: &Section) -> Result<Option<Morph>, Error> {
        let data = self.original;
        let ty = section.code as u16;
        if section.category() != Some(4) || section.driver() != 1 || !matches!(ty & !9, 0x10 | 0x20)
        {
            return Ok(None);
        }
        let reset = ty & 8 != 0;
        let normal = ty & 1 != 0;
        let start = primitive.header.start;
        if primitive.header.len() != if reset { 20 } else { 28 } {
            return Ok(None);
        }
        if section.span.len() != 8 + 4 * section.count {
            return Err(invalid(section.span.start, "MIMe index count"));
        }
        let id_at = if reset { start } else { start + 8 };
        let keys = if reset { 0 } else { word(data, start + 4)? };
        if keys > 32 {
            return Err(invalid(start + 4, "MIMe key count"));
        }
        let weights = if reset || word(data, start)? == 0 {
            None
        } else {
            let a = pointer(data, start)?;
            extent(data, a, keys, 4)?;
            Some(a)
        };
        let streams = Streams {
            bytes: data,
            diff: pointer(data, id_at + 4)?,
            original: pointer(data, id_at + 8)?,
            base: pointer(data, id_at + if normal { 16 } else { 12 })?,
            keys,
            weights,
        };
        let mut morph = Morph {
            id: word(data, id_at)? as u16,
            normal,
            differences: vec![],
            resets: vec![],
            links: vec![],
        };
        let mut budget = 100_000usize;
        for index in (section.span.start + 8..section.span.end).step_by(4) {
            let at = relative(data, streams.diff, index)?;
            let desc = word(data, at)?;
            let (links, n) = (desc & 65535, desc >> 16);
            budget = budget
                .checked_sub(n + links)
                .ok_or(Error::Limit { maximum: 100_000 })?;
            if reset {
                if links != 0 {
                    return Err(invalid(at, "MIMe reset header"));
                }
                streams.reset(&mut morph, at, n)?;
            } else {
                streams.difference(&mut morph, at, n, links)?;
            }
        }
        Ok(Some(morph))
    }
}
