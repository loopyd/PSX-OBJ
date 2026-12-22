use crate::{
    document::Error,
    table::{extent, word},
};
use std::collections::BTreeMap;

#[derive(Debug)]
pub struct Packet<'a> {
    pub buffers: [&'a [u8]; 2],
    pub vertices: Vec<usize>,
}

#[derive(Debug)]
pub struct Group<'a> {
    pub kind: u16,
    pub packets: Vec<Packet<'a>>,
}

#[derive(Debug)]
pub struct Model<'a> {
    pub objects: Vec<Vec<usize>>,
    pub groups: BTreeMap<usize, Group<'a>>,
    pub vertices: BTreeMap<usize, &'a [u8; 8]>,
}

fn invalid(offset: usize, field: &'static str) -> Error {
    Error::Invalid { offset, field }
}

fn decode_at(data: &[u8], relative: bool) -> Result<Model<'_>, Error> {
    let start = word(data, 4)?;
    let pool = word(data, 8)?;
    let end = if pool == 0 { data.len() } else { pool };
    if start >= end || end > data.len() || start < 16 || !start.is_multiple_of(4) {
        return Err(invalid(4, "PMD section"));
    }
    let count = word(data, 12)?;
    if !(1..=4096).contains(&count) {
        return Err(invalid(12, "PMD count"));
    }
    let mut objects = Vec::new();
    let mut cursor = 16;
    let mut groups = BTreeMap::new();
    let mut ends = BTreeMap::new();
    let mut vertices = BTreeMap::new();
    let mut remaining = 250_000usize;
    for _ in 0..count {
        let slots = extent(&data[..start], cursor + 4, word(data, cursor)?, 4)?;
        cursor = slots.end;
        let mut object = Vec::new();
        for slot in slots.step_by(4) {
            let raw = word(data, slot)?;
            let pos = raw
                .checked_add(if relative { start } else { 0 })
                .ok_or(Error::Overflow { offset: slot })?;
            if pos < start || pos >= end || !pos.is_multiple_of(4) {
                return Err(invalid(slot, "group pointer"));
            }
            object.push(pos);
            if groups.contains_key(&pos) {
                continue;
            }
            let header = word(data, pos)?;
            let kind = (header >> 16) as u16;
            let count = header & 65535;
            if kind > 63 || count == 0 {
                return Err(invalid(pos, "group header"));
            }
            remaining = remaining
                .checked_sub(count)
                .ok_or(Error::Limit { maximum: 250_000 })?;
            let k = 3 + usize::from(kind & 1);
            let packet =
                4 * (1 + k + if kind & 2 != 0 { k } else { 1 } + if kind & 4 == 0 { k } else { 0 });
            let shared = kind & 8 != 0;
            let stride = if shared { 4 } else { 8 };
            let size = packet * 2 + k * stride;
            let span = extent(&data[..end], pos + 4, count, size)?;
            if let Some((&other, _)) = ends
                .range(..span.end)
                .next_back()
                .filter(|(_, end)| **end > pos)
            {
                return Err(invalid(other, "overlap"));
            }
            ends.insert(pos, span.end);
            let mut packets = Vec::new();
            for offset in span.step_by(size) {
                let body = offset + 2 * packet;
                let mut ids = Vec::new();
                for at in (body..body + k * stride).step_by(stride) {
                    let id = if shared {
                        let delta = word(data, at)?;
                        if pool == 0 || !delta.is_multiple_of(8) {
                            return Err(invalid(at, "shared vertex"));
                        }
                        pool.checked_add(delta)
                            .ok_or(Error::Overflow { offset: at })?
                    } else {
                        at
                    };
                    let bytes = &data[extent(data, id, 1, 8)?];
                    vertices.insert(id, bytes.try_into().unwrap());
                    ids.push(id);
                }
                packets.push(Packet {
                    buffers: [&data[offset..offset + packet], &data[offset + packet..body]],
                    vertices: ids,
                });
            }
            groups.insert(pos, Group { kind, packets });
        }
        objects.push(object);
    }
    Ok(Model {
        objects,
        groups,
        vertices,
    })
}

pub fn decode(data: &[u8]) -> Result<Model<'_>, Error> {
    if word(data, 0)? != 66 {
        return Err(invalid(0, "PMD"));
    }
    match (decode_at(data, false), decode_at(data, true)) {
        (Ok(_), Ok(_)) => Err(invalid(4, "ambiguous PMD pointer base")),
        (Ok(model), _) | (_, Ok(model)) => Ok(model),
        (Err(error), _) => Err(error),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn same_vertex_in_two_buffers_and_independent_group() {
        let mut data: Vec<u8> = [66u32, 28, 152, 1, 2, 28, 96, 0x40001]
            .into_iter()
            .flat_map(u32::to_le_bytes)
            .collect();
        data.resize(96, 0);
        data[32] = 1;
        data[52] = 2;
        data.extend(0xc0001u32.to_le_bytes());
        data.resize(140, 0);
        data.extend([0u32, 8, 0].into_iter().flat_map(u32::to_le_bytes));
        data.resize(168, 0);
        let model = decode(&data).unwrap();
        assert_eq!(model.objects[0], [28, 96]);
        let inline = &model.groups[&28].packets[0];
        assert_eq!(inline.buffers[0][0], 1);
        assert_eq!(inline.buffers[1][0], 2);
        assert_eq!(inline.vertices, [72, 80, 88]);
        assert_eq!(model.groups[&96].packets[0].vertices, [152, 160, 152]);
        assert_eq!(model.vertices.len(), 5);
        compare_tmd(inline, &model.groups[&96].packets[0]);
        assert!(decode(&data[..167]).is_err());
        data[144] = 1;
        assert!(decode(&data).is_err());
    }
    fn compare_tmd(inline: &Packet<'_>, shared: &Packet<'_>) {
        use crate::tmd::{self, Body};
        let mut data: Vec<_> = [65u32, 0, 2, 56, 3, 80, 2, 96, 2, 0, 56, 3, 80, 2, 128, 1, 0]
            .into_iter()
            .flat_map(u32::to_le_bytes)
            .collect();
        data.resize(108, 0);
        for [normal, a, b, c] in [[1, 0, 1, 2], [0, 0, 1, 0], [1, 2, 1, 0]] {
            data.extend([4, 3, 0, 32, 255, 0, 0, 32, normal, 0, a, 0, b, 0, c, 0]);
        }
        let objects = tmd::decode(&data).unwrap();
        assert_eq!(objects.len(), 2);
        assert!(std::ptr::eq(objects[0].vertices, objects[1].vertices));
        let indices = |group: &Packet<'_>| {
            group
                .vertices
                .iter()
                .map(|offset| ((offset - group.vertices[0]) / 8) as u16)
                .collect::<Vec<_>>()
        };
        let expected = [
            (indices(inline), 1),
            (indices(shared), 0),
            (vec![2, 1, 0], 1),
        ];
        let packets = objects
            .iter()
            .flat_map(|o| &o.primitives)
            .collect::<Vec<_>>();
        assert_eq!(packets.len(), expected.len());
        for (packet, (ids, normal)) in packets.iter().zip(expected) {
            let Body::Polygon {
                vertices, normals, ..
            } = &packet.body
            else {
                panic!()
            };
            assert_eq!(vertices, &ids);
            assert_eq!(normals, &[normal]);
        }
    }
    #[test]
    fn ambiguous_group() {
        let mut data: Vec<u8> = [66u32, 24, 0, 1, 1, 24, 0x40001]
            .into_iter()
            .flat_map(u32::to_le_bytes)
            .collect();
        data.resize(116, 0);
        data[48..52].copy_from_slice(&0x40001u32.to_le_bytes());
        assert_eq!(
            decode(&data).unwrap_err(),
            invalid(4, "ambiguous PMD pointer base")
        );
    }
}
