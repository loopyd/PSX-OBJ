mod sequence;
pub use sequence::*;

#[derive(Debug, Clone, Copy)]
pub enum Blend {
    Average,
    Add,
    Subtract,
    QuarterAdd,
}

impl Blend {
    pub fn rgb555(self, background: u16, foreground: u16) -> u16 {
        let channel = |shift: u32| {
            let b = (background >> shift) & 31;
            let f = (foreground >> shift) & 31;
            let value = match self {
                Self::Average => (b + f) >> 1,
                Self::Add => (b + f).min(31),
                Self::Subtract => b.saturating_sub(f),
                Self::QuarterAdd => (b + (f >> 2)).min(31),
            };
            value << shift
        };
        channel(0) | channel(5) | channel(10)
    }
}

#[test]
fn saturates_without_channel_carry() {
    for (mode, expected) in [
        (Blend::Average, 10),
        (Blend::Add, 20),
        (Blend::Subtract, 4),
        (Blend::QuarterAdd, 14),
    ] {
        assert_eq!(mode.rgb555(12 * 1057, 8 * 1057), expected * 1057);
    }
    assert_eq!(Blend::Add.rgb555(31, 1), 31);
    assert_eq!(Blend::Subtract.rgb555(0x8000, 1), 0);
}

mod polygon;
pub use polygon::*;

#[derive(Clone, Copy, Default)]
pub struct Mask {
    pub test: bool,
    pub force: bool,
}

#[derive(Clone, PartialEq, Eq)]
pub struct Vram(Box<[u16]>);

impl Default for Vram {
    fn default() -> Self {
        Self(vec![0; 1024 * 512].into_boxed_slice())
    }
}

impl Vram {
    pub fn words(&self) -> &[u16] {
        &self.0
    }
    pub fn read(&self, [x, y]: [usize; 2]) -> u16 {
        self.0[(y & 511) * 1024 + (x & 1023)]
    }
    fn write(&mut self, [x, y]: [usize; 2], value: u16, mask: Mask) {
        let dest = &mut self.0[(y & 511) * 1024 + (x & 1023)];
        if !mask.test || *dest & 0x8000 == 0 {
            *dest = value | ((mask.force as u16) << 15);
        }
    }
    pub fn upload(
        &mut self,
        at: [u16; 2],
        size: [u16; 2],
        words: &[u16],
        mask: Mask,
    ) -> Result<(), InvalidTransfer> {
        let [w, h] = dimensions(size)?;
        if words.len() != w * h {
            return Err(InvalidTransfer);
        }
        for (i, &value) in words.iter().enumerate() {
            self.write(
                [usize::from(at[0]) + i % w, usize::from(at[1]) + i / w],
                value,
                mask,
            );
        }
        Ok(())
    }
    pub fn copy(
        &mut self,
        from: [u16; 2],
        to: [u16; 2],
        size: [u16; 2],
        mask: Mask,
    ) -> Result<(), InvalidTransfer> {
        let [w, h] = dimensions(size)?;
        for y in 0..h {
            for x in (0..w).step_by(128) {
                let count = (w - x).min(128);
                let mut row = [0; 128];
                for (i, word) in row[..count].iter_mut().enumerate() {
                    *word = self.read([usize::from(from[0]) + x + i, usize::from(from[1]) + y]);
                }
                for (i, &word) in row[..count].iter().enumerate() {
                    self.write(
                        [usize::from(to[0]) + x + i, usize::from(to[1]) + y],
                        word,
                        mask,
                    );
                }
            }
        }
        Ok(())
    }
}

#[derive(Debug, PartialEq, Eq)]
pub struct InvalidTransfer;
fn dimensions([w, h]: [u16; 2]) -> Result<[usize; 2], InvalidTransfer> {
    if !(1..=1024).contains(&w) || !(1..=512).contains(&h) {
        return Err(InvalidTransfer);
    }
    Ok([w.into(), h.into()])
}
