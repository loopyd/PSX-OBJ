use crate::{Container, document::Error, signature};
use std::ops::Range;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Format {
    Tmd,
    Pmd,
    Tod,
    Hmd,
}

#[derive(Debug)]
pub struct Layout {
    pub format: Format,
    pub table: Range<usize>,
    pub records: Vec<Range<usize>>,
}

fn invalid(offset: usize, field: &'static str) -> Error {
    Error::Invalid { offset, field }
}

pub(crate) fn extent(
    data: &[u8],
    start: usize,
    count: usize,
    stride: usize,
) -> Result<Range<usize>, Error> {
    let overflow = Error::Overflow { offset: start };
    let length = count.checked_mul(stride).ok_or(overflow)?;
    let end = start
        .checked_add(length)
        .ok_or(Error::Overflow { offset: start })?;
    if end > data.len() {
        return Err(Error::Bounds {
            offset: start,
            length,
        });
    }
    Ok(start..end)
}

pub(crate) fn word(data: &[u8], pos: usize) -> Result<usize, Error> {
    let bytes = &data[extent(data, pos, 1, 4)?];
    Ok(u32::from_le_bytes(bytes.try_into().unwrap()) as usize)
}

fn pointer(data: &[u8], slot: usize, base: usize, min: usize) -> Result<usize, Error> {
    let offset = word(data, slot)?
        .checked_add(base)
        .ok_or(Error::Overflow { offset: slot })?;
    if offset < min || !offset.is_multiple_of(4) || offset >= data.len() {
        return Err(invalid(slot, "pointer"));
    }
    Ok(offset)
}

fn count(data: &[u8], slot: usize, max: usize) -> Result<usize, Error> {
    let n = word(data, slot)?;
    if !(1..=max).contains(&n) {
        return Err(invalid(slot, "count"));
    }
    Ok(n)
}

fn push(records: &mut Vec<Range<usize>>, span: Range<usize>) -> Result<(), Error> {
    if records.len() >= 1_000_000 {
        return Err(Error::Limit { maximum: 1_000_000 });
    }
    records.push(span);
    Ok(())
}

fn tmd(data: &[u8]) -> Result<Layout, Error> {
    if word(data, 4)? != 0 {
        return Err(invalid(4, "mapped TMD needs relocation"));
    }
    let table = extent(data, 12, count(data, 8, 4096)?, 28)?;
    let mut records = Vec::new();
    for obj in table.clone().step_by(28) {
        for slot in [obj, obj + 8, obj + 16] {
            let n = word(data, slot + 4)?;
            if n == 0 {
                continue;
            }
            let mut start = pointer(data, slot, 12, table.end)?;
            if slot != obj + 16 {
                if n > 65536 {
                    return Err(invalid(slot + 4, "vector count"));
                }
                push(&mut records, extent(data, start, n, 8)?)?;
            } else {
                for _ in 0..n {
                    let words = 1 + ((word(data, start)? >> 8) & 255);
                    let packet = extent(data, start, words, 4)?;
                    start = packet.end;
                    push(&mut records, packet)?;
                }
            }
        }
    }
    Ok(Layout {
        format: Format::Tmd,
        table,
        records,
    })
}

fn pmd(data: &[u8]) -> Result<Layout, Error> {
    let base = pointer(data, 4, 0, 16)?;
    if word(data, 8)? != 0 {
        pointer(data, 8, 0, base)?;
    }
    let mut records = Vec::new();
    let mut cursor = 16;
    for _ in 0..count(data, 12, 4096)? {
        let slots = extent(&data[..base], cursor + 4, word(data, cursor)?, 4)?;
        cursor = slots.end;
        for slot in slots.step_by(4) {
            let start = pointer(data, slot, 0, base)?;
            push(&mut records, extent(data, start, 1, 4)?)?;
        }
    }
    Ok(Layout {
        format: Format::Pmd,
        table: 16..cursor,
        records,
    })
}

fn hmd(data: &[u8]) -> Result<Layout, Error> {
    if word(data, 0)? != 80 || word(data, 4)? > 1 {
        return Err(invalid(4, "HMD flags"));
    }
    let n = count(data, 12, 4098)?;
    if n < 2 {
        return Err(invalid(12, "HMD block count"));
    }
    let table = extent(data, 16, n, 4)?;
    let mut records = Vec::new();
    for slot in std::iter::once(8).chain(table.clone().step_by(4)) {
        let words = word(data, slot)?;
        if slot != 8 && words == 0 {
            continue;
        }
        let start = words
            .checked_mul(4)
            .ok_or(Error::Overflow { offset: slot })?;
        if start < table.end {
            return Err(invalid(slot, "HMD table reference"));
        }
        records.push(extent(data, start, 1, 4)?);
    }
    Ok(Layout {
        format: Format::Hmd,
        table,
        records,
    })
}

fn tod(data: &[u8]) -> Result<Layout, Error> {
    let mut records = Vec::new();
    let mut cursor = 8;
    let mut previous = None;
    for _ in 0..count(data, 4, 100_000)? {
        let header = word(data, cursor)?;
        let frame = extent(data, cursor, header & 65535, 4)?;
        let tick = word(data, cursor + 4)?;
        if frame.len() < 8 || previous.is_some_and(|p| tick <= p) {
            return Err(invalid(cursor, "TOD frame"));
        }
        previous = Some(tick);
        cursor += 8;
        for _ in 0..header >> 16 {
            let words = word(&data[..frame.end], cursor)? >> 24;
            if words == 0 {
                return Err(invalid(cursor, "TOD packet size"));
            }
            let packet = extent(&data[..frame.end], cursor, words, 4)?;
            cursor = packet.end;
            push(&mut records, packet)?;
        }
        if cursor != frame.end {
            return Err(invalid(cursor, "TOD frame size"));
        }
    }
    if cursor != data.len() {
        return Err(invalid(cursor, "TOD trailing bytes"));
    }
    Ok(Layout {
        format: Format::Tod,
        table: 8..cursor,
        records,
    })
}

pub fn inspect(data: &[u8]) -> Result<Layout, Error> {
    match signature(data) {
        Some(Container::Tmd) => tmd(data),
        Some(Container::Pmd) => pmd(data),
        Some(Container::HmdOrTod) => match (hmd(data), tod(data)) {
            (Ok(_), Ok(_)) => Err(invalid(0, "ambiguous HMD/TOD")),
            (Ok(layout), _) | (_, Ok(layout)) => Ok(layout),
            (Err(e), Err(_)) if data[2..4] == [0, 0] => Err(e),
            (_, Err(e)) => Err(e),
        },
        None => Err(invalid(0, "unknown signature")),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn bytes(words: &[u32]) -> Vec<u8> {
        words.iter().flat_map(|n| n.to_le_bytes()).collect()
    }
    #[test]
    fn structural_collision() {
        let model = bytes(&[80, 1, 7, 3, 0, 0, 0, 0]);
        let motion = bytes(&[80, 1, 2, 0]);
        assert_eq!(inspect(&model).unwrap().format, Format::Hmd);
        assert_eq!(inspect(&motion).unwrap().format, Format::Tod);
        for input in [model, motion] {
            for end in 0..input.len() {
                assert!(inspect(&input[..end]).is_err());
            }
        }
        assert!(inspect(&bytes(&[80, 1, 7, 3, 0, 8, 0, 0])).is_err());
    }
    #[test]
    fn pointer_bases() {
        let mut data = bytes(&[65, 0, 1, 28, 1, 0, 0, 0, 0, 0, 0, 0]);
        assert_eq!(inspect(&data).unwrap().records[0], 40..48);
        data[3 * 4] = 40;
        assert!(inspect(&data).is_err());
        assert!(inspect(&bytes(&[66, 24, 0, 1, 1, 28, 0])).is_err());
    }
}
