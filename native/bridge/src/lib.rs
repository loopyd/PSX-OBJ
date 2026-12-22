mod hierarchy;
mod mesh;

// SAFETY: the versioned psx_obj prefix is reserved for this module.
#[unsafe(no_mangle)]
pub extern "C" fn psx_obj_abi_version() -> u32 {
    1
}

use psx_rasterizer::Blend;
use psx_sony::{Container, signature};

// SAFETY: this module owns the psx_obj_v1 symbol namespace.
#[unsafe(no_mangle)]
pub extern "C" fn psx_obj_v1_signature(word: u32) -> u32 {
    match signature(&word.to_le_bytes()) {
        Some(Container::Tmd) => 0x41,
        Some(Container::Pmd) => 0x42,
        Some(Container::HmdOrTod) => 0x50,
        None => 0,
    }
}

// SAFETY: this module owns the psx_obj_v1 symbol namespace.
#[unsafe(no_mangle)]
pub extern "C" fn psx_obj_v1_blend(mode: u32, background: u16, foreground: u16) -> i32 {
    let blend = match mode {
        0 => Blend::Average,
        1 => Blend::Add,
        2 => Blend::Subtract,
        3 => Blend::QuarterAdd,
        _ => return -1,
    };
    i32::from(blend.rgb555(background, foreground))
}

/// Returns a format code, or minus one minus the byte offset of the error.
///
/// # Safety
/// A non-null input must point to length readable bytes for the duration of this call.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn psx_obj_v1_inspect(input: *const u8, length: usize) -> i64 {
    use psx_sony::{
        document::Error,
        table::{self, Format},
    };
    if input.is_null() || length > 32 * 1024 * 1024 {
        return -1;
    }
    // SAFETY: the caller guarantees readable storage and the size is bounded above.
    let bytes = unsafe { std::slice::from_raw_parts(input, length) };
    std::panic::catch_unwind(|| {
        match table::inspect(bytes).and_then(|layout| {
            if layout.format == Format::Hmd && bytes.get(4) == Some(&0) {
                psx_sony::hmd::decode(bytes)?;
            }
            Ok(layout)
        }) {
            Ok(layout) => match layout.format {
                Format::Tmd => 65,
                Format::Pmd => 66,
                Format::Hmd => 80,
                Format::Tod => 81,
            },
            Err(Error::Invalid {
                field: "HMD coordinate cycle",
                ..
            }) => i64::MIN,
            Err(Error::Invalid {
                field: "HMD primitive cycle",
                ..
            }) => i64::MIN + 1,
            Err(
                Error::Bounds { offset, .. }
                | Error::Invalid { offset, .. }
                | Error::Overflow { offset },
            ) => -1 - offset as i64,
            Err(_) => -1,
        }
    })
    .unwrap_or(-1)
}

/// Draw packed little-endian screen triangles (three i16 pairs and one RGB8 triple).
/// The destination is a 320 by 240 top-down RGB555 surface in native byte order.
///
/// # Safety
/// Input must be readable for length bytes. Output must be aligned, exclusively
/// writable for capacity u16 words and disjoint from the input.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn psx_obj_v1_frame(
    input: *const u8,
    length: usize,
    sky: u16,
    output: *mut u16,
    capacity: usize,
) -> i32 {
    use psx_rasterizer::{Draw, Mask, Vertex, Vram};
    if input.is_null()
        || output.is_null()
        || !length.is_multiple_of(15)
        || length > 15 * 100_000
        || capacity < 320 * 240
    {
        return -1;
    }
    // SAFETY: input is bounded above and readable by the caller contract.
    let bytes = unsafe { std::slice::from_raw_parts(input, length) };
    std::panic::catch_unwind(|| {
        let mut vram = Vram::default();
        let state = Draw {
            clip: [0, 0, 319, 239],
            ..Draw::default()
        };
        if vram
            .upload([0, 0], [320, 240], &vec![sky; 320 * 240], Mask::default())
            .is_err()
        {
            return -1;
        }
        for packet in bytes.as_chunks::<15>().0 {
            let xy = |i: usize| i16::from_le_bytes([packet[i], packet[i + 1]]);
            vram.triangle(
                state,
                [0, 4, 8].map(|i| Vertex {
                    xy: [xy(i), xy(i + 2)],
                    rgb: [packet[12], packet[13], packet[14]],
                    ..Vertex::default()
                }),
            );
        }
        // SAFETY: caller provides non-overlapping aligned storage, capacity checked above.
        let surface = unsafe { std::slice::from_raw_parts_mut(output, 320 * 240) };
        for (row, src) in surface
            .as_chunks_mut::<320>()
            .0
            .iter_mut()
            .zip(vram.words().as_chunks::<1024>().0)
        {
            row.copy_from_slice(&src[..320]);
        }
        0
    })
    .unwrap_or(-1)
}

/// Validate a TIM and report bit depth and image and palette rectangles in VRAM words.
///
/// # Safety
/// Input must reference length readable bytes. Output must point to nine aligned,
/// writable u16 values disjoint from the input.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn psx_obj_v1_tim(input: *const u8, length: usize, output: *mut u16) -> i32 {
    if input.is_null() || output.is_null() || length > 32 * 1024 * 1024 {
        return -1;
    }
    // SAFETY: the caller provides the checked lengths of disjoint buffers.
    let bytes = unsafe { std::slice::from_raw_parts(input, length) };
    std::panic::catch_unwind(|| {
        let Ok(tim) = psx_sony::tim::decode(bytes) else {
            return -1;
        };
        let rect = |b: &psx_sony::tim::Block| [b.x, b.y, b.width, b.height];
        let mut info = [0u16; 9];
        info[0] = 16 / tim.depth.per_word() as u16;
        info[1..5].copy_from_slice(&rect(&tim.image));
        if let Some(clut) = tim.clut.as_ref() {
            info[5..].copy_from_slice(&rect(clut));
        }
        // SAFETY: only the fixed nine-word output is written.
        unsafe { std::ptr::copy_nonoverlapping(info.as_ptr(), output, info.len()) };
        0
    })
    .unwrap_or(-1)
}
fn camera_packets(mut bytes: &[u8], sky: u16) -> Option<psx_rasterizer::Vram> {
    use psx_rasterizer::{Depth, Draw, Mask, Texture, Vertex, Vram};
    let mut vram = Vram::default();
    vram.upload([0, 0], [320, 240], &vec![sky; 320 * 240], Mask::default())
        .ok()?;
    let (&count, rest) = bytes.split_first()?;
    bytes = rest;
    let mut textures = Vec::new();
    let mut x = 0u16;
    for slot in 0..count {
        let (&bits, rest) = bytes.split_first()?;
        let (depth, width) = match bits {
            4 => (Depth::Indexed4, 64u16),
            16 => (Depth::Direct, 256u16),
            _ => return None,
        };
        if x + width > 1024 {
            return None;
        }
        let page = [x, 256];
        let clut = [u16::from(slot) * 16, 240];
        let (image, rest) = rest.split_at_checked(usize::from(width) * 512)?;
        let words = |raw: &[u8]| {
            raw.as_chunks::<2>()
                .0
                .iter()
                .copied()
                .map(u16::from_le_bytes)
                .collect::<Vec<_>>()
        };
        vram.upload(page, [width, 256], &words(image), Mask::default())
            .ok()?;
        bytes = if bits == 4 {
            let (colors, tail) = rest.split_at_checked(32)?;
            vram.upload(clut, [16, 1], &words(colors), Mask::default())
                .ok()?;
            tail
        } else {
            rest
        };
        textures.push(Texture {
            page,
            clut,
            depth,
            window_mask: [0; 2],
            window_offset: [0; 2],
            raw: false,
        });
        x += width;
    }
    let (packets, tail) = bytes.as_chunks::<22>();
    if !tail.is_empty() || packets.len() > 100_000 {
        return None;
    }
    for packet in packets {
        let texture = match packet[15] {
            255 => None,
            index => Some(*textures.get(usize::from(index))?),
        };
        let xy = |i: usize| i16::from_le_bytes([packet[i], packet[i + 1]]);
        let state = Draw {
            clip: [0, 0, 319, 239],
            texture,
            ..Draw::default()
        };
        vram.triangle(
            state,
            [0, 1, 2].map(|i| Vertex {
                xy: [xy(4 * i), xy(4 * i + 2)],
                rgb: [packet[12], packet[13], packet[14]],
                uv: [packet[16 + i * 2], packet[17 + i * 2]],
            }),
        );
    }
    Some(vram)
}

/// Render a page table followed by 22-byte projected triangles.
///
/// # Safety
/// Input must be readable for length bytes. Output must be aligned, exclusively
/// writable for capacity u16 words and disjoint from the input.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn psx_obj_v1_camera(
    input: *const u8,
    length: usize,
    sky: u16,
    output: *mut u16,
    capacity: usize,
) -> i32 {
    if input.is_null() || output.is_null() || length > 3_000_000 || capacity < 320 * 240 {
        return -1;
    }
    // SAFETY: input is bounded and readable by the caller contract.
    let bytes = unsafe { std::slice::from_raw_parts(input, length) };
    let Ok(Some(vram)) = std::panic::catch_unwind(|| camera_packets(bytes, sky)) else {
        return -1;
    };
    // SAFETY: capacity and alignment follow the output contract.
    let surface = unsafe { std::slice::from_raw_parts_mut(output, 320 * 240) };
    for (row, src) in surface
        .as_chunks_mut::<320>()
        .0
        .iter_mut()
        .zip(vram.words().as_chunks::<1024>().0)
    {
        row.copy_from_slice(&src[..320]);
    }
    0
}

#[test]
fn camera_page_bounds_and_sampling() {
    let mut payload = vec![1, 4];
    payload.extend([0x11; 32768]);
    payload.extend([0; 32]);
    payload[32772] = 31;
    let mut packet = [0u8; 22];
    packet[4] = 20;
    packet[10] = 20;
    packet[12..15].fill(128);
    payload.extend(packet);
    let vram = camera_packets(&payload, 123).unwrap();
    assert_eq!(vram.read([2, 2]), 31);
    assert_eq!(vram.read([18, 18]), 123);
    assert!(camera_packets(&payload[..32770], 0).is_none());
    assert!(camera_packets(&payload[..payload.len() - 1], 0).is_none());
    payload[32770 + 32 + 15] = 1;
    assert!(camera_packets(&payload, 0).is_none());
}
