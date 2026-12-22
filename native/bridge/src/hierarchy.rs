use psx_sony::hmd::{decode, geometry::Vector};

fn vector(data: &mut Vec<u8>, v: &Vector) {
    data.extend((v.offset as u32).to_le_bytes());
    data.extend(v.index.to_le_bytes());
    for x in v.xyz {
        data.extend(x.to_le_bytes());
    }
}

fn records(bytes: &[u8]) -> Option<Vec<u8>> {
    let model = decode(bytes).ok()?;
    let mut out = Vec::new();
    out.extend((model.coordinates.len() as u32).to_le_bytes());
    for node in &model.coordinates {
        out.extend((node.offset as u32).to_le_bytes());
        out.extend(node.parent.map_or(-1, |p| p as i32).to_le_bytes());
        for value in node.matrix {
            out.extend(value.to_le_bytes());
        }
        for value in node.translation {
            out.extend(value.to_le_bytes());
        }
    }
    let mut shared = psx_sony::hmd::geometry::Shared::default();
    let mut remaining = 100_000usize;
    for (block, chain) in model.blocks.iter().enumerate() {
        for &offset in chain {
            let primitive = &model.primitives[&offset];
            for (i, section) in primitive.sections.iter().enumerate() {
                remaining = remaining.checked_sub(1)?;
                if let Some(tracks) = model.tracks(primitive, section).ok()? {
                    remaining = remaining.checked_sub(tracks.len())?;
                    for value in [
                        block,
                        section.span.start,
                        section.code as usize,
                        u32::MAX as usize - 1,
                        tracks.len(),
                    ] {
                        out.extend((value as u32).to_le_bytes());
                    }
                    for track in tracks {
                        remaining = remaining.checked_sub(track.keys.len())?;
                        for value in [
                            track.coordinate,
                            track.registers,
                            track.sequence,
                            track.speed as usize,
                            track.loop_tick.unwrap_or(u32::MAX) as usize,
                            track.keys.len(),
                        ] {
                            out.extend((value as u32).to_le_bytes());
                        }
                        for k in track.keys {
                            for value in
                                [k.descriptor as u32, k.parameter as u32, k.tick, k.algorithm]
                            {
                                out.extend(value.to_le_bytes());
                            }
                            for v in k.translation {
                                out.extend(v.to_le_bytes());
                            }
                            for v in k.rotation.into_iter().chain(k.scale) {
                                out.extend(v.to_le_bytes());
                            }
                        }
                    }
                    continue;
                }
                if let Some(morph) = model.morph(primitive, section).ok()? {
                    remaining = remaining.checked_sub(
                        morph.resets.len() + morph.links.len() + morph.differences.len(),
                    )?;
                    for v in [
                        block,
                        section.span.start,
                        section.code as usize,
                        u32::MAX as usize,
                        usize::from(morph.id),
                        morph.resets.len(),
                        morph.links.len(),
                        morph.differences.len(),
                    ] {
                        out.extend((v as u32).to_le_bytes());
                    }
                    for r in morph.resets {
                        for v in [r.targets.start, r.targets.end, r.originals.start, r.changed] {
                            out.extend((v as u32).to_le_bytes());
                        }
                    }
                    for link in morph.links {
                        out.extend((link as u32).to_le_bytes());
                    }
                    for d in morph.differences {
                        remaining = remaining.checked_sub(d.targets.len() / 8)?;
                        for v in [
                            d.targets.start,
                            d.targets.end,
                            d.vectors.start,
                            usize::from(d.slot),
                        ] {
                            out.extend((v as u32).to_le_bytes());
                        }
                        out.extend(d.weight.unwrap_or(0).to_le_bytes());
                        out.extend(u32::from(d.weight.is_some()).to_le_bytes());
                    }
                    continue;
                }
                if shared
                    .update(bytes, primitive, section, block, &mut remaining)
                    .ok()?
                {
                    continue;
                }
                if let Some(images) = model.images(primitive, section).ok()? {
                    remaining = remaining.checked_sub(images.len())?;
                    for v in [
                        block,
                        section.span.start,
                        section.code as usize,
                        u32::MAX as usize - 2,
                        images.len(),
                    ] {
                        out.extend((v as u32).to_le_bytes());
                    }
                    for image in images {
                        out.extend((image.pixels.start as u32).to_le_bytes());
                        out.extend(u32::from(image.palette).to_le_bytes());
                        for v in image.rect {
                            out.extend(v.to_le_bytes());
                        }
                    }
                    continue;
                }
                let mut polys = if block > 0 && block <= model.coordinates.len() {
                    model.polygons(offset, i).ok()?.unwrap_or_default()
                } else {
                    Vec::new()
                };
                remaining = remaining.checked_sub(polys.len())?;
                if section.category() == Some(1) {
                    let mut external = false;
                    for p in &mut polys {
                        for (normal, items) in [(false, &mut p.vertices), (true, &mut p.normals)] {
                            for v in items {
                                let (owner, source) = shared.resolve(bytes, v, normal).ok()?;
                                external |= owner != block;
                                *v = source;
                            }
                        }
                    }
                    if external {
                        polys.clear();
                    }
                }
                for value in [
                    block,
                    section.span.start,
                    section.code as usize,
                    polys.len(),
                ] {
                    out.extend((value as u32).to_le_bytes());
                }
                for p in polys {
                    out.extend((p.span.start as u32).to_le_bytes());
                    out.extend((p.span.len() as u32).to_le_bytes());
                    out.extend([
                        p.vertices.len() as u8,
                        p.normals.len() as u8,
                        p.colors.len() as u8,
                        p.texture.len() as u8,
                    ]);
                    for v in p.vertices.iter().chain(&p.normals) {
                        vector(&mut out, v);
                    }
                    for item in p.colors.iter().chain(&p.texture) {
                        out.extend(item);
                    }
                }
            }
        }
    }
    Some(out)
}

/// Return the required byte count, or -1 for an invalid or oversized model.
/// A short output region receives nothing.
///
/// # Safety
/// Input must point to length readable bytes. A nonnull output must reference
/// capacity writable bytes disjoint from the input.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn psx_obj_v1_hierarchy(
    input: *const u8,
    length: usize,
    output: *mut u8,
    capacity: usize,
) -> i64 {
    if input.is_null() || length > 32 * 1024 * 1024 {
        return -1;
    }
    // SAFETY: input is readable under the contract above.
    let bytes = unsafe { std::slice::from_raw_parts(input, length) };
    std::panic::catch_unwind(|| {
        let Some(data) = records(bytes) else {
            return -1;
        };
        if !output.is_null() && capacity >= data.len() {
            // SAFETY: the output meets the capacity and disjointness requirements.
            unsafe { std::ptr::copy_nonoverlapping(data.as_ptr(), output, data.len()) }
        }
        data.len() as i64
    })
    .unwrap_or(-1)
}
