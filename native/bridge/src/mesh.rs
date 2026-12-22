use psx_sony::{pmd, tmd};
use std::collections::BTreeMap;

fn fields(out: &mut Vec<u8>, items: &[usize]) {
    out.extend(items.iter().flat_map(|n| (*n as u32).to_le_bytes()));
}

fn tmd_records(data: &[u8]) -> Option<Vec<u8>> {
    let objects = tmd::decode(data).ok()?;
    let mut out = Vec::new();
    let mut budget = 1_000_000usize;
    for obj in objects {
        budget = budget.checked_sub(obj.vertices.len() + obj.primitives.len())?;
        fields(&mut out, &[obj.vertices.len(), obj.primitives.len()]);
        out.extend(obj.scale.to_le_bytes());
        for point in obj.vertices {
            fields(
                &mut out,
                &[point.as_ptr() as usize - data.as_ptr() as usize],
            );
        }
        for p in obj.primitives {
            let tmd::Body::Polygon {
                vertices,
                normals,
                colors,
                texture,
            } = p.body
            else {
                return None;
            };
            fields(&mut out, &[p.span.start, p.span.len()]);
            out.extend([
                p.flags,
                p.mode,
                vertices.len() as u8,
                normals.len() as u8,
                colors.len() as u8,
                texture.len() as u8,
            ]);
            out.extend(vertices.iter().flat_map(|&v| u32::from(v).to_le_bytes()));
            for index in normals {
                out.extend(index.to_le_bytes());
                out.extend(&obj.normals[usize::from(index)][..6]);
            }
            out.extend(colors.as_flattened());
            out.extend(texture.as_flattened());
        }
    }
    Some(out)
}

fn pmd_records(data: &[u8]) -> Option<Vec<u8>> {
    let model = pmd::decode(data).ok()?;
    let mut out = Vec::new();
    let mut budget = 250000usize;
    for object in model.objects {
        let mut points = BTreeMap::new();
        let mut packets = Vec::new();
        let mut count = 0;
        for id in object {
            let group = &model.groups[&id];
            if group.kind & 4 == 0 {
                return None;
            }
            budget = budget.checked_sub(group.packets.len())?;
            count += group.packets.len();
            for p in &group.packets {
                let buffer = p.buffers[0];
                let n = p.vertices.len();
                let size = 2 * buffer.len() + n * if group.kind & 8 != 0 { 4 } else { 8 };
                fields(
                    &mut packets,
                    &[buffer.as_ptr() as usize - data.as_ptr() as usize, size],
                );
                packets.extend([0, group.kind as u8, n as u8, 0, 1, 0]);
                for &addr in &p.vertices {
                    let next = points.len();
                    let slot = *points.entry(addr).or_insert(next);
                    fields(&mut packets, &[slot]);
                }
                packets.extend(&buffer[4..8]);
            }
        }
        fields(&mut out, &[points.len(), count, 0]);
        let mut ordered = vec![0; points.len()];
        for (addr, slot) in points {
            ordered[slot] = addr;
        }
        fields(&mut out, &ordered);
        out.extend(packets);
    }
    Some(out)
}

/// Return the packed mesh size or -1 for unsupported packets.
/// Short output buffers are left unchanged.
///
/// # Safety
/// The input is readable for length bytes. Non-null output must provide
/// capacity writable bytes disjoint from input.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn psx_obj_v1_mesh(
    input: *const u8,
    length: usize,
    output: *mut u8,
    capacity: usize,
) -> i64 {
    // SAFETY: the input and output requirements are identical.
    unsafe {
        transfer(input, length, output, capacity, |bytes| {
            match bytes.first() {
                Some(65) => tmd_records(bytes),
                Some(66) => pmd_records(bytes),
                _ => None,
            }
        })
    }
}

/// Compile shared PMD packets and RSD companions from an unmapped flat TMD.
///
/// # Safety
/// The input is readable for length bytes. Non-null output must provide
/// capacity writable bytes disjoint from input.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn psx_obj_v1_standalone(
    input: *const u8,
    length: usize,
    output: *mut u8,
    capacity: usize,
) -> i64 {
    // SAFETY: the input and output requirements are identical.
    unsafe {
        transfer(input, length, output, capacity, |bytes| {
            let set = psx_sony::standalone::compile(bytes).ok()?;
            let mut out = Vec::new();
            for file in [
                &set.pmd,
                &set.companions["model.rsd"],
                &set.companions["model.ply"],
                &set.companions["model.mat"],
            ] {
                fields(&mut out, &[file.len()]);
                out.extend(file);
            }
            Some(out)
        })
    }
}

unsafe fn transfer(
    input: *const u8,
    length: usize,
    output: *mut u8,
    capacity: usize,
    encode: fn(&[u8]) -> Option<Vec<u8>>,
) -> i64 {
    if input.is_null() || length > 32 << 20 {
        return -1;
    }
    // SAFETY: input length is bounded and caller guarantees readable storage.
    let bytes = unsafe { std::slice::from_raw_parts(input, length) };
    std::panic::catch_unwind(|| {
        let records = encode(bytes);
        let Some(out) = records else {
            return -1;
        };
        if !output.is_null() && capacity >= out.len() {
            // SAFETY: caller provides nonoverlapping output with checked capacity.
            unsafe { std::ptr::copy_nonoverlapping(out.as_ptr(), output, out.len()) };
        }
        out.len() as i64
    })
    .unwrap_or(-1)
}

fn rsd_records(mut data: &[u8]) -> Option<Vec<u8>> {
    let mut files = BTreeMap::new();
    let mut root = None;
    while !data.is_empty() {
        let (header, rest) = data.split_at_checked(8)?;
        let name_len = u32::from_le_bytes(header[..4].try_into().ok()?) as usize;
        let size = u32::from_le_bytes(header[4..].try_into().ok()?) as usize;
        let (name, rest) = rest.split_at_checked(name_len)?;
        let name = std::str::from_utf8(name).ok()?;
        let (file, rest) = rest.split_at_checked(size)?;
        root.get_or_insert(name);
        if files.insert(name.to_owned(), file.to_vec()).is_some() {
            return None;
        }
        data = rest;
    }
    let set = psx_sony::rsd::Set::open(&files, root?).ok()?;
    let positions = set.positions().ok()?;
    let mut out = Vec::new();
    fields(&mut out, &[positions.len(), set.polygons.len()]);
    out.extend(positions.into_iter().flatten().flat_map(f64::to_le_bytes));
    for (index, row) in set.polygons.iter().enumerate() {
        let material = set.materials.get(&index)?;
        if !matches!(*material.get(2)?, "C" | "G") {
            return None;
        }
        let size = if row[0] == "0" { 3 } else { 4 };
        out.push(size as u8);
        for vertex in &row[1..=size] {
            out.extend(vertex.parse::<u32>().ok()?.to_le_bytes());
        }
        for channel in material.get(3..6)? {
            out.push(channel.parse::<u8>().ok()?);
        }
    }
    Some(out)
}

/// Read length-prefixed name/data pairs, RSD first.
///
/// # Safety
/// Input must be readable for length bytes and non-null output must
/// provide capacity writable bytes disjoint from input.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn psx_obj_v1_rsd(
    input: *const u8,
    length: usize,
    output: *mut u8,
    capacity: usize,
) -> i64 {
    // SAFETY: transfer has the same buffer contract.
    unsafe { transfer(input, length, output, capacity, rsd_records) }
}

/// Emit ordered source ticks and checked packet payloads.
///
/// # Safety
/// Input must be readable for length bytes and non-null output must
/// provide capacity writable bytes disjoint from input.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn psx_obj_v1_tod(
    input: *const u8,
    length: usize,
    output: *mut u8,
    capacity: usize,
) -> i64 {
    // SAFETY: transfer has the same buffer contract.
    unsafe {
        transfer(input, length, output, capacity, |bytes| {
            let motion = psx_sony::tod::decode(bytes).ok()?;
            let mut out = motion.resolution.to_le_bytes().to_vec();
            let mut previous = None;
            for frame in motion.frames {
                if previous.is_some_and(|tick| tick >= frame.tick) {
                    return None;
                }
                previous = Some(frame.tick);
                out.extend(frame.tick.to_le_bytes());
                let size: usize = frame
                    .packets
                    .iter()
                    .map(|packet| 4 + 4 * packet.words.len())
                    .sum();
                fields(&mut out, &[frame.packets.len(), size]);
                for p in frame.packets {
                    out.extend(p.id.to_le_bytes());
                    out.extend([p.code, (p.words.len() + 1) as u8]);
                    out.extend(p.words.into_iter().flat_map(u32::to_le_bytes));
                }
            }
            Some(out)
        })
    }
}
