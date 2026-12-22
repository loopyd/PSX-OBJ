use psx_rasterizer::{Blend, Command, Depth, Draw, Mask, Sequence, Texture, Vertex, Vram};
use std::{
    env,
    fs::File,
    io::{Read, Write},
    path::Path,
};

fn signed(value: u32) -> i16 {
    ((value as i16) << 5) >> 5
}
fn rgb(word: u32) -> [u8; 3] {
    [word as u8, (word >> 8) as u8, (word >> 16) as u8]
}
fn xy(word: u32) -> [i16; 2] {
    [signed(word), signed(word >> 16)]
}

fn compile(input: &[u8]) -> Result<(Sequence, Vec<usize>), String> {
    if !input.len().is_multiple_of(4) {
        return Err("unaligned command stream".into());
    }
    let mut words = input
        .as_chunks::<4>()
        .0
        .iter()
        .copied()
        .map(u32::from_le_bytes)
        .enumerate();
    let mut commands = Vec::new();
    let mut offsets = Vec::new();
    let mut state = Draw::default();
    let mut page = 0;
    let mut window = 0;
    let mut initialized = 0;
    let mut pixels = 0usize;
    while let Some((index, word)) = words.next() {
        if commands.len() >= 65536 {
            return Err("packet budget".into());
        }
        let mut next = || {
            words
                .next()
                .map(|(_, w)| w)
                .ok_or_else(|| format!("short packet at word {index}"))
        };
        let op = word >> 24;
        let command = match op {
            0 | 1 => continue,
            0xe1..=0xe6 => {
                initialized |= 1 << (op - 0xe1);
                let a = (word & 1023) as i16;
                let b = ((word >> 10) & 511) as i16;
                match op {
                    0xe1 => page = word & 0x3fff,
                    0xe2 => window = word,
                    0xe3 => state.clip[..2].copy_from_slice(&[a, b]),
                    0xe4 => state.clip[2..].copy_from_slice(&[a, b]),
                    0xe5 => state.offset = [signed(word), signed(word >> 11)],
                    _ => {
                        state.mask = Mask {
                            test: word & 2 != 0,
                            force: word & 1 != 0,
                        }
                    }
                }
                continue;
            }
            2 => {
                let dst = next()?;
                let size = next()?;
                let w = ((size & 1023) + 15) & !15;
                let h = (size >> 16) & 511;
                if w == 0 || h == 0 {
                    continue;
                }
                pixels += (w * h) as usize;
                if pixels > 8 * 1024 * 1024 {
                    return Err("fill budget".into());
                }
                let [r, g, b] = rgb(word).map(|c| u16::from(c >> 3));
                Command::Upload {
                    at: [(dst & 0x3f0) as u16, ((dst >> 16) & 511) as u16],
                    size: [w as u16, h as u16],
                    words: vec![r | (g << 5) | (b << 10); (w * h) as usize].into_boxed_slice(),
                    mask: Mask::default(),
                }
            }
            0x20..=0x3f | 0x60..=0x7f => {
                if initialized != 63 {
                    return Err(format!("missing GP0 draw state at word {index}"));
                }
                let rect = op >= 0x60;
                let textured = op & 4 != 0;
                let quad = op & 8 != 0;
                state.gouraud = !rect && op & 16 != 0;
                let mut vertices = [Vertex::default(); 4];
                let mut clut = 0;
                for (i, v) in vertices
                    .iter_mut()
                    .take(if rect {
                        1
                    } else if quad {
                        4
                    } else {
                        3
                    })
                    .enumerate()
                {
                    v.rgb = rgb(if state.gouraud && i != 0 {
                        next()?
                    } else {
                        word
                    });
                    v.xy = xy(next()?);
                    if textured {
                        let uv = next()?;
                        v.uv = [uv as u8, (uv >> 8) as u8];
                        match i {
                            0 => clut = uv >> 16,
                            1 => page = page & !511 | ((uv >> 16) & 511),
                            _ => (),
                        }
                    }
                }
                if page & 0x3800 != 0 {
                    return Err(format!("unsupported texture state at word {index}"));
                }
                state.dither = !rect && page & 512 != 0;
                state.blend = (op & 2 != 0).then_some(
                    [
                        Blend::Average,
                        Blend::Add,
                        Blend::Subtract,
                        Blend::QuarterAdd,
                    ][((page >> 5) & 3) as usize],
                );
                state.texture = if textured {
                    let depth = match page >> 7 & 3 {
                        0 => Depth::Indexed4,
                        1 => Depth::Indexed8,
                        2 => Depth::Direct,
                        _ => return Err("reserved texture depth".into()),
                    };
                    Some(Texture {
                        page: [((page & 15) * 64) as u16, ((page & 16) * 16) as u16],
                        clut: [((clut & 63) * 16) as u16, ((clut >> 6) & 511) as u16],
                        depth,
                        raw: op & 1 != 0,
                        window_mask: [(window & 31) as u8, ((window >> 5) & 31) as u8],
                        window_offset: [((window >> 10) & 31) as u8, ((window >> 15) & 31) as u8],
                    })
                } else {
                    None
                };
                let [a, b, c, _] = vertices;
                if rect {
                    let size = match (op >> 3) & 3 {
                        0 => {
                            let s = next()?;
                            [(s & 1023) as u16, ((s >> 16) & 511) as u16]
                        }
                        1 => [1; 2],
                        2 => [8; 2],
                        _ => [16; 2],
                    };
                    Command::Rectangle(state, a, size)
                } else if quad {
                    Command::Quad(state, vertices)
                } else {
                    Command::Triangle(state, [a, b, c])
                }
            }
            _ => return Err(format!("unsupported opcode {op:#04x} at word {index}")),
        };
        offsets.push(index * 4);
        commands.push(command);
    }
    Ok((Sequence::recorded(commands), offsets))
}

fn read(path: &Path, max: u64) -> Result<Vec<u8>, Box<dyn std::error::Error>> {
    let mut bytes = Vec::new();
    File::open(path)?.take(max + 1).read_to_end(&mut bytes)?;
    if bytes.len() as u64 > max {
        return Err("capture exceeds limit".into());
    }
    Ok(bytes)
}

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let mut args = env::args_os().skip(1);
    let root = args.next().ok_or("expected capture folder")?;
    let root = Path::new(&root);
    let destination = args.next().ok_or("expected fresh RGB555 output path")?;
    let initial = read(&root.join("initial-vram.bin"), 1048576)?;
    let expected = read(&root.join("final-vram.bin"), 1048576)?;
    if initial.len() != 1048576 || expected.len() != 1048576 {
        return Err("invalid VRAM length".into());
    }
    let words = initial
        .as_chunks::<2>()
        .0
        .iter()
        .copied()
        .map(u16::from_le_bytes)
        .collect::<Vec<_>>();
    let mut memory = Vram::default();
    memory
        .upload([0, 0], [1024, 512], &words, Mask::default())
        .map_err(|_| "initial VRAM")?;
    let (sequence, offsets) = compile(&read(&root.join("commands.bin"), 4194304)?)?;
    let result = sequence
        .start(&memory)
        .finish()
        .map_err(|_| "invalid transfer")?;
    let bytes = result
        .words()
        .iter()
        .flat_map(|x| x.to_le_bytes())
        .collect::<Vec<_>>();
    File::create_new(destination)?.write_all(&bytes)?;
    let mut different = expected
        .as_chunks::<2>()
        .0
        .iter()
        .zip(result.words())
        .enumerate()
        .filter(|(_, (a, b))| u16::from_le_bytes(**a) != **b);
    println!("drawing and transfer commands {}", offsets.len());
    if let Some((i, (a, b))) = different.next() {
        let at = [i % 1024, i / 1024];
        println!(
            "{} differing words, first {at:?} emulator={:#06x} replay={b:#06x}",
            1 + different.count(),
            u16::from_le_bytes(*a)
        );
        for (n, pixel) in sequence.start(&memory).trace(at).map_err(|_| "trace")? {
            println!("byte {} {pixel:?}", offsets[n]);
        }
        return Err("VRAM mismatch".into());
    }
    println!("identical VRAM");
    Ok(())
}
