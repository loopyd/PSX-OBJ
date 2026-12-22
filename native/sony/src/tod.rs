use crate::{
    document::Error,
    table::{self, Format, word},
};

#[derive(Debug, PartialEq, Eq)]
pub struct Motion {
    pub resolution: u16,
    pub frames: Vec<Frame>,
}
#[derive(Debug, PartialEq, Eq)]
pub struct Frame {
    pub tick: u32,
    pub packets: Vec<Packet>,
}
#[derive(Debug, PartialEq, Eq)]
pub struct Packet {
    pub id: u16,
    pub code: u8,
    pub words: Vec<u32>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Kind {
    Attributes,
    Transform,
    Model,
    Parent,
    Matrix,
    Light,
    Camera,
    Create,
    Kill,
    Opaque,
}

fn invalid(offset: usize, field: &'static str) -> Error {
    Error::Invalid { offset, field }
}

impl Packet {
    pub fn kind(&self) -> Kind {
        use Kind::*;
        match self.code & 15 {
            0 => Attributes,
            1 => Transform,
            2 => Model,
            3 => Parent,
            4 => Matrix,
            6 => Light,
            7 => Camera,
            8 if self.code == 8 => Create,
            8 if self.code == 24 => Kill,
            _ => Opaque,
        }
    }

    pub fn differential(&self) -> bool {
        match self.kind() {
            Kind::Transform | Kind::Light => self.code & 16 != 0,
            Kind::Camera => self.code & 32 != 0,
            _ => false,
        }
    }

    pub fn visibility(&self) -> Option<bool> {
        match (self.kind(), self.words.as_slice()) {
            (Kind::Attributes, [mask, value]) if mask >> 31 == 0 => Some(value >> 31 == 0),
            _ => None,
        }
    }

    fn validate(&self, offset: usize) -> Result<(), Error> {
        use Kind::*;
        let flags = self.code >> 4;
        let has = |bit: u8| usize::from(flags & bit != 0);
        let expected = match self.kind() {
            Attributes => 2,
            Model | Parent => 1,
            Matrix => 8,
            Create | Kill => 0,
            Transform => 3 * has(2) + 2 * has(4) + 3 * has(8),
            Light => 3 * has(2) + has(4),
            Camera if flags & 1 == 0 => 6 * has(4) + has(8),
            Camera => 3 * has(4) + 3 * has(8),
            Opaque => self.words.len(),
        };
        if expected != self.words.len()
            || expected >= 255
            || expected == 0 && matches!(self.kind(), Transform | Light | Camera)
        {
            return Err(invalid(offset, "TOD packet length"));
        }
        Ok(())
    }
}

pub fn decode(data: &[u8]) -> Result<Motion, Error> {
    let layout = table::inspect(data)?;
    if layout.format != Format::Tod {
        return Err(invalid(0, "TOD"));
    }
    let mut frames = Vec::new();
    let mut cursor = 8;
    let mut records = layout.records.into_iter();
    while cursor < data.len() {
        let header = word(data, cursor)?;
        let tick = word(data, cursor + 4)? as u32;
        let mut packets = Vec::new();
        for _ in 0..(header >> 16) {
            let span = records.next().ok_or(invalid(cursor, "TOD packet"))?;
            let raw = &data[span.clone()];
            let packet = Packet {
                id: u16::from_le_bytes([raw[0], raw[1]]),
                code: raw[2],
                words: raw[4..]
                    .as_chunks::<4>()
                    .0
                    .iter()
                    .copied()
                    .map(u32::from_le_bytes)
                    .collect(),
            };
            packet.validate(span.start)?;
            packets.push(packet);
        }
        frames.push(Frame { tick, packets });
        cursor += 4 * (header & 65535);
    }
    Ok(Motion {
        resolution: u16::from_le_bytes([data[2], data[3]]),
        frames,
    })
}

impl Motion {
    pub fn encode(&self) -> Result<Vec<u8>, Error> {
        if !(1..=100_000).contains(&self.frames.len()) {
            return Err(invalid(4, "frame count"));
        }
        let mut result = vec![80, 0];
        result.extend(self.resolution.to_le_bytes());
        result.extend((self.frames.len() as u32).to_le_bytes());
        let mut last = None;
        let mut budget = 1_000_000usize;
        for frame in &self.frames {
            let start = result.len();
            if last.is_some_and(|tick| frame.tick <= tick) {
                return Err(invalid(start, "TOD frame order"));
            }
            last = Some(frame.tick);
            budget = budget
                .checked_sub(frame.packets.len())
                .ok_or(Error::Limit { maximum: 1_000_000 })?;
            let count =
                u16::try_from(frame.packets.len()).map_err(|_| invalid(start, "packet count"))?;
            result.extend([0, 0]);
            result.extend(count.to_le_bytes());
            result.extend(frame.tick.to_le_bytes());
            for packet in &frame.packets {
                packet.validate(result.len())?;
                result.extend(packet.id.to_le_bytes());
                result.extend([packet.code, 1 + packet.words.len() as u8]);
                for word in &packet.words {
                    result.extend(word.to_le_bytes())
                }
                if result.len() - start > 4 * 65535 {
                    return Err(invalid(start, "frame size"));
                }
            }
            let words = ((result.len() - start) / 4) as u16;
            result[start..start + 2].copy_from_slice(&words.to_le_bytes());
        }
        Ok(result)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn mixed_motion_roundtrip() {
        let mut source = vec![80, 0, 2, 0, 1, 0, 0, 0, 0, 0, 10, 0, 0, 0, 0, 0];
        for (code, words) in [
            (8, 0),
            (2, 1),
            (3, 1),
            (0, 2),
            (0xe1, 8),
            (0x91, 3),
            (4, 8),
            (0x66, 4),
            (0xc7, 7),
            (24, 0),
        ] {
            source.extend([7, 0, code, words + 1]);
            for n in 0..words {
                source.extend([n, 0, 0, 128 * n.min(1)])
            }
        }
        source[8] = ((source.len() - 8) / 4) as u8;
        let mut motion = decode(&source).unwrap();
        assert_eq!(motion.encode().unwrap(), source);
        let packets = &motion.frames[0].packets;
        assert_eq!(packets[3].visibility(), Some(false));
        assert!(packets[5].differential());
        assert_eq!(packets[6].kind(), Kind::Matrix);
        assert_eq!(packets[7].kind(), Kind::Light);
        assert_eq!(packets[8].kind(), Kind::Camera);
        for end in 0..source.len() {
            assert!(decode(&source[..end]).is_err());
        }
        motion.frames[0].packets[6].words.pop();
        assert!(motion.encode().is_err());
    }
}
