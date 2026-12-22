use super::{Error, Model, Primitive, Section, extent, invalid, word};
use std::collections::BTreeSet;

#[derive(Debug)]
pub struct Key {
    pub descriptor: usize,
    pub parameter: usize,
    pub tick: u32,
    pub algorithm: u32,
    pub translation: [i32; 3],
    pub rotation: [i16; 3],
    pub scale: [i16; 3],
}

#[derive(Debug)]
pub struct Track {
    pub coordinate: usize,
    pub registers: usize,
    pub sequence: usize,
    pub speed: i8,
    pub keys: Vec<Key>,
    pub loop_tick: Option<u32>,
}

struct Streams<'a> {
    data: &'a [u8],
    kinds: usize,
    controls: usize,
    parameters: usize,
}

fn advance(data: &[u8], start: usize, index: usize) -> Result<usize, Error> {
    Ok(extent(data, start, index, 4)?.end)
}

impl Streams<'_> {
    fn key(&self, at: usize, desc: usize, tick: u32) -> Result<Option<Key>, Error> {
        let data = self.data;
        let index = desc >> 24;
        if index >= word(data, self.kinds)? & 0x7fff_ffff {
            return Err(invalid(at, "HMD interpolation index"));
        }
        let algorithm = word(data, advance(data, self.kinds + 4, index)?)? as u32;
        if algorithm & !0x0080_ffff != 0
            || (algorithm >> 12) & 15 > 5
            || !matches!(algorithm & 15, 0 | 1 | 9)
            || (algorithm >> 4) & 15 > 1
            || (algorithm >> 8) & 15 > 1
            || algorithm & 0xfff == 0
        {
            return Ok(None);
        }
        let parameter = advance(data, self.parameters, desc & 65535)?;
        let mut pos = parameter;
        let mut translation = [0; 3];
        if algorithm & 15 == 1 {
            for x in &mut translation {
                *x = word(data, pos)? as i32;
                pos += 4;
            }
        }
        let mut triple = || -> Result<[i16; 3], Error> {
            let part = &data[extent(data, pos, 3, 2)?];
            pos += 6;
            Ok(std::array::from_fn(|i| {
                i16::from_le_bytes([part[i * 2], part[i * 2 + 1]])
            }))
        };
        if algorithm & 15 == 9 {
            translation = triple()?.map(i32::from);
        }
        let rotation = if algorithm & 0xf0 != 0 {
            triple()?
        } else {
            [0; 3]
        };
        let scale = if algorithm & 0xf00 != 0 {
            triple()?
        } else {
            [4096; 3]
        };
        Ok(Some(Key {
            descriptor: at,
            parameter,
            tick,
            algorithm,
            translation,
            rotation,
            scale,
        }))
    }

    fn follow(&self, track: &mut Track, entry: usize, budget: &mut usize) -> Result<bool, Error> {
        let mut index = entry & 65535;
        let mut sid = (entry >> 16) & 127;
        let mut tick = 0u32;
        let mut seen = std::collections::BTreeMap::new();
        loop {
            *budget = budget
                .checked_sub(1)
                .ok_or(Error::Limit { maximum: 100000 })?;
            let at = advance(self.data, self.controls, index)?;
            if at >= self.parameters {
                return Err(invalid(at, "HMD control index"));
            }
            if let Some(start) = seen.insert((index, sid), tick) {
                track.loop_tick = Some(start);
                return Ok(start < tick);
            }
            let desc = word(self.data, at)?;
            index += 1;
            match desc >> 30 {
                0 | 1 => {
                    tick += ((desc >> 16) & 255) as u32;
                    let Some(key) = self.key(at, desc, tick)? else {
                        return Ok(false);
                    };
                    track.keys.push(key);
                }
                2 => {
                    let condition = (desc >> 16) & 127;
                    if condition == 0 || sid == 0 || condition == sid && sid != 127 {
                        index = desc & 65535;
                        if condition != 0 {
                            sid = (desc >> 23) & 127;
                        }
                    }
                }
                _ => return Ok((desc >> 23) & 127 == 1 && !track.keys.is_empty()),
            }
        }
    }
}

impl Model<'_> {
    pub fn tracks(&self, prim: &Primitive, section: &Section) -> Result<Option<Vec<Track>>, Error> {
        if section.category() != Some(3) || section.driver() & 127 != 0 {
            return Ok(None);
        }
        let data = self.original;
        let start = prim.header.start;
        let count = word(data, start)?;
        if count < 5 || count > prim.header.len() / 4 {
            return Ok(None);
        }
        let stream = |index: usize| -> Result<usize, Error> {
            let field = start + 4 * index;
            let offset = word(data, field)? & 0x7fff_ffff;
            if offset == 0 || offset >= data.len() / 4 {
                return Err(invalid(field, "HMD animation stream"));
            }
            Ok(offset * 4)
        };
        let streams = Streams {
            data,
            kinds: stream(1)?,
            controls: stream(2)?,
            parameters: stream(3)?,
        };
        if streams.controls >= streams.parameters {
            return Ok(None);
        }
        let mut pos = section.span.start + 8;
        let mut tracks = Vec::new();
        let mut budget = 100000;
        let mut bindings = BTreeSet::new();
        for _ in 0..section.count {
            let update = word(data, pos)? & 0x7fff_ffff;
            let slot = update >> 24;
            if slot < 4 || slot >= count {
                return Err(invalid(pos, "HMD animation section"));
            }
            let target = advance(data, stream(slot)?, update & 0xff_ffff)?;
            let Ok(coordinate) = self
                .coordinates
                .binary_search_by_key(&target, |node| node.offset)
            else {
                return Ok(None);
            };
            if !bindings.insert(coordinate) {
                return Ok(None);
            }
            let layout = word(data, pos + 4)?;
            let sequences = (layout >> 16) & 0x7fff;
            let size = layout & 0x7fff;
            let end = advance(data, pos, size)?;
            if sequences == 0 || size < 6 + sequences || end > section.span.end {
                return Err(invalid(pos, "HMD sequence registers"));
            }
            let speed = data[pos + 13] as i8;
            if speed <= 0 {
                return Ok(None);
            }
            for sequence in 0..sequences {
                let entry = word(data, pos + 24 + 4 * sequence)?;
                let mut track = Track {
                    coordinate,
                    registers: pos,
                    sequence,
                    speed,
                    keys: vec![],
                    loop_tick: None,
                };
                if !streams.follow(&mut track, entry, &mut budget)? {
                    return Ok(None);
                }
                tracks.push(track);
            }
            pos = end;
        }
        if pos != section.span.end {
            return Err(invalid(pos, "HMD trailing registers"));
        }
        Ok(Some(tracks))
    }
}
