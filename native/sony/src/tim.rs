use crate::{
    document::Error,
    table::{extent, word},
};
use std::ops::Range;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Depth {
    Indexed4,
    Indexed8,
    Direct16,
}
impl Depth {
    pub fn per_word(self) -> usize {
        match self {
            Self::Indexed4 => 4,
            Self::Indexed8 => 2,
            Self::Direct16 => 1,
        }
    }
}

#[derive(Debug)]
pub struct Block {
    pub x: u16,
    pub y: u16,
    pub width: u16,
    pub height: u16,
    pub words: Vec<u16>,
    span: Range<usize>,
}

#[derive(Debug)]
pub struct Tim<'a> {
    source: &'a [u8],
    pub depth: Depth,
    pub clut: Option<Block>,
    pub image: Block,
}

fn invalid(offset: usize, field: &'static str) -> Error {
    Error::Invalid { offset, field }
}

fn block(source: &[u8], start: usize) -> Result<Block, Error> {
    let length = word(source, start)?;
    let span = extent(source, start, 1, length)?;
    if length < 12 {
        return Err(invalid(start, "TIM block size"));
    }
    let bytes = &source[span.clone()];
    let pair = |i: usize| u16::from_le_bytes([bytes[i], bytes[i + 1]]);
    let (x, y, width, height) = (pair(4), pair(6), pair(8), pair(10));
    let count = usize::from(width) * usize::from(height);
    if count == 0
        || x.checked_add(width).is_none_or(|end| end > 1024)
        || y.checked_add(height).is_none_or(|end| end > 512)
        || count * 2 + 12 > length
    {
        return Err(invalid(start, "TIM transfer bounds"));
    }
    let words = bytes[12..12 + 2 * count]
        .as_chunks::<2>()
        .0
        .iter()
        .copied()
        .map(u16::from_le_bytes)
        .collect();
    Ok(Block {
        x,
        y,
        width,
        height,
        words,
        span,
    })
}

pub fn decode(source: &[u8]) -> Result<Tim<'_>, Error> {
    if word(source, 0)? != 16 {
        return Err(invalid(0, "TIM signature"));
    }
    let flags = word(source, 4)?;
    let depth = match flags & 7 {
        0 => Depth::Indexed4,
        1 => Depth::Indexed8,
        2 => Depth::Direct16,
        _ => return Err(invalid(4, "unsupported TIM depth")),
    };
    let clut = if flags & 8 != 0 {
        Some(block(source, 8)?)
    } else {
        None
    };
    let image = block(source, clut.as_ref().map_or(8, |b| b.span.end))?;
    Ok(Tim {
        source,
        depth,
        clut,
        image,
    })
}

impl Tim<'_> {
    pub fn width(&self) -> usize {
        self.depth.per_word() * usize::from(self.image.width)
    }
    fn address(&self, x: usize, y: usize) -> Result<(usize, u32, u16), Error> {
        let per = self.depth.per_word();
        if x >= self.width() || y >= usize::from(self.image.height) {
            return Err(invalid(self.image.span.start, "texel"));
        }
        let bits = 16 / per;
        Ok((
            y * usize::from(self.image.width) + x / per,
            (bits * (x % per)) as u32,
            (65535u32 >> (16 - bits)) as u16,
        ))
    }
    pub fn sample(&self, x: usize, y: usize) -> Result<u16, Error> {
        let (index, shift, mask) = self.address(x, y)?;
        let value = self
            .image
            .words
            .get(index)
            .ok_or(invalid(index, "TIM word"))?;
        Ok((value >> shift) & mask)
    }
    pub fn set(&mut self, x: usize, y: usize, value: u16) -> Result<(), Error> {
        let (index, shift, mask) = self.address(x, y)?;
        if value > mask {
            return Err(invalid(index, "TIM value"));
        }
        let word = self
            .image
            .words
            .get_mut(index)
            .ok_or(invalid(index, "TIM word"))?;
        *word = (*word & !(mask << shift)) | (value << shift);
        Ok(())
    }
    pub fn encode(&self) -> Result<Vec<u8>, Error> {
        let original = decode(self.source)?;
        if original.depth != self.depth || original.clut.is_some() != self.clut.is_some() {
            return Err(invalid(4, "TIM layout"));
        }
        let mut bytes = self.source.to_vec();
        for (b, old) in self
            .clut
            .iter()
            .chain([&self.image])
            .zip(original.clut.iter().chain([&original.image]))
        {
            if b.width != old.width
                || b.height != old.height
                || b.span != old.span
                || b.words.len() != old.words.len()
            {
                return Err(invalid(old.span.start, "TIM allocation"));
            }
            let start = b.span.start;
            bytes[start + 4..start + 6].copy_from_slice(&b.x.to_le_bytes());
            bytes[start + 6..start + 8].copy_from_slice(&b.y.to_le_bytes());
            for (pair, w) in bytes[start + 12..b.span.end]
                .as_chunks_mut::<2>()
                .0
                .iter_mut()
                .zip(&b.words)
            {
                pair.copy_from_slice(&w.to_le_bytes())
            }
        }
        decode(&bytes)?;
        Ok(bytes)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn packed_rows() {
        for (flags, width) in [(8u32, 4u16), (9, 8), (2, 16)] {
            let mut raw = 16u32.to_le_bytes().to_vec();
            raw.extend(flags.to_le_bytes());
            if flags & 8 != 0 {
                let count = if flags == 8 { 16u16 } else { 256 };
                raw.extend((12 + 2 * u32::from(count)).to_le_bytes());
                raw.extend([0u16, 1, count, 1].into_iter().flat_map(u16::to_le_bytes));
                raw.resize(raw.len() + 2 * usize::from(count), 0);
            }
            raw.extend((14 + 2 * u32::from(width)).to_le_bytes());
            raw.extend([0u16, 0, width, 1].into_iter().flat_map(u16::to_le_bytes));
            raw.resize(raw.len() + 2 * usize::from(width), 0x81);
            raw.extend([0xab, 0xcd]);
            let mut image = decode(&raw).unwrap();
            assert_eq!(image.width(), 16);
            assert_eq!(image.image.width, width);
            assert_eq!(image.encode().unwrap(), raw);
            if flags == 2 {
                assert!(image.clut.is_none());
                assert_eq!(image.sample(0, 0).unwrap(), 0x8181)
            }
            let old = image.sample(0, 0).unwrap();
            image.set(1, 0, 3).unwrap();
            let encoded = image.encode().unwrap();
            let result = decode(&encoded).unwrap();
            assert_eq!(result.sample(0, 0).unwrap(), old);
            assert_eq!(result.sample(1, 0).unwrap(), 3);
            assert!(encoded.ends_with(&[0xab, 0xcd]));
            assert!(decode(&raw[..raw.len() - 1]).is_err());
        }
    }
}
