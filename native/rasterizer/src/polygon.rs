use crate::{Blend, Mask, Vram};

#[derive(Clone, Copy)]
pub enum Depth {
    Indexed4,
    Indexed8,
    Direct,
}

#[derive(Clone, Copy)]
pub struct Texture {
    pub page: [u16; 2],
    pub clut: [u16; 2],
    pub depth: Depth,
    pub window_mask: [u8; 2],
    pub window_offset: [u8; 2],
    pub raw: bool,
}

#[derive(Clone, Copy, Default)]
pub struct Vertex {
    pub xy: [i16; 2],
    pub uv: [u8; 2],
    pub rgb: [u8; 3],
}

#[derive(Clone, Copy)]
pub struct Draw {
    pub clip: [i16; 4],
    pub offset: [i16; 2],
    pub mask: Mask,
    pub blend: Option<Blend>,
    pub texture: Option<Texture>,
    pub gouraud: bool,
    pub dither: bool,
}
impl Default for Draw {
    fn default() -> Self {
        Self {
            clip: [0, 0, 1023, 511],
            offset: [0; 2],
            mask: Mask::default(),
            blend: None,
            texture: None,
            gouraud: false,
            dither: false,
        }
    }
}

const ONE: i64 = 1 << 16;

#[derive(Clone, Copy)]
struct Corner {
    x: i64,
    y: i64,
    channels: [i64; 5],
}

impl Corner {
    fn new(v: Vertex, offset: [i16; 2]) -> Self {
        let [u, vv] = v.uv;
        let [r, g, b] = v.rgb;
        Self {
            x: i64::from(v.xy[0]) + i64::from(offset[0]),
            y: i64::from(v.xy[1]) + i64::from(offset[1]),
            channels: [u, vv, r, g, b].map(i64::from),
        }
    }
    fn x_at(self, other: Self, y: i64) -> i64 {
        self.x * ONE + (other.x - self.x) * ONE * (y - self.y) / (other.y - self.y)
    }
    fn row(self, other: Self, y: i64) -> [i64; 5] {
        let dy = y - self.y;
        let height = other.y - self.y;
        std::array::from_fn(|i| {
            let change = (other.channels[i] - self.channels[i]) * ONE;
            let delta = if i < 2 {
                (change / height) * dy
            } else {
                change * dy / height
            };
            self.channels[i] * ONE + delta
        })
    }
}

const DITHER: [[i32; 4]; 4] = [
    [-4, 0, -3, 1],
    [2, -2, 3, -1],
    [-3, 1, -4, 0],
    [3, -1, 2, -2],
];

#[derive(Debug, Clone, Copy)]
pub struct Sample {
    pub address: [usize; 2],
    pub palette: Option<[usize; 2]>,
    pub word: u16,
}

#[derive(Debug, PartialEq, Eq)]
pub enum Outcome {
    Written,
    Transparent,
    Masked,
}

#[derive(Debug)]
pub struct Pixel {
    pub before: u16,
    pub after: u16,
    pub sample: Option<Sample>,
    pub outcome: Outcome,
}

impl Vram {
    pub fn sample(&self, t: Texture, uv: [u8; 2]) -> u16 {
        self.fetch(t, uv).word
    }

    fn fetch(&self, t: Texture, uv: [u8; 2]) -> Sample {
        let [u, v] = [0, 1].map(|i| {
            let mask = t.window_mask[i] << 3;
            usize::from((uv[i] & !mask) | ((t.window_offset[i] << 3) & mask))
        });
        let bits = match t.depth {
            Depth::Indexed4 => 4,
            Depth::Indexed8 => 8,
            Depth::Direct => 16,
        };
        let address = [
            usize::from(t.page[0]) + u * bits / 16,
            usize::from(t.page[1]) + v,
        ];
        let address = [address[0] & 1023, address[1] & 511];
        let packed = self.read(address);
        if bits == 16 {
            return Sample {
                address,
                palette: None,
                word: packed,
            };
        }
        let index = (packed >> (u * bits % 16)) & ((1 << bits) - 1);
        let palette = [
            (usize::from(t.clut[0]) + usize::from(index)) & 1023,
            usize::from(t.clut[1]) & 511,
        ];
        Sample {
            address,
            palette: Some(palette),
            word: self.read(palette),
        }
    }

    pub fn quad(&mut self, state: Draw, vertices: [Vertex; 4]) {
        self.draw_quad(state, vertices, &mut |_, _| {});
    }

    pub(crate) fn draw_quad(
        &mut self,
        state: Draw,
        [a, b, c, d]: [Vertex; 4],
        observe: &mut impl FnMut([usize; 2], Pixel),
    ) {
        let mut second = [b, c, d];
        if !state.gouraud {
            second[0].rgb = a.rgb;
        }
        self.draw_triangle(state, second, observe);
        self.draw_triangle(state, [a, b, c], observe);
    }
    pub fn triangle(&mut self, state: Draw, vertices: [Vertex; 3]) {
        self.draw_triangle(state, vertices, &mut |_, _| {});
    }
    pub(crate) fn draw_triangle(
        &mut self,
        state: Draw,
        vertices: [Vertex; 3],
        observe: &mut impl FnMut([usize; 2], Pixel),
    ) {
        let mut points = vertices.map(|v| Corner::new(v, state.offset));
        points.sort_by_key(|v| v.y);
        let [a, b, c] = points;
        if a.y == c.y {
            return;
        }
        let fraction = (b.y - a.y) * ONE / (c.y - a.y);
        let gap = |top: i64, mid: i64, bottom: i64| (top - mid) * ONE + (bottom - top) * fraction;
        let width = gap(a.x, b.x, c.x);
        if width == 0 {
            return;
        }
        let divisor = width.signum() * width.abs().max(ONE / 16);
        let gradient: [i64; 5] = std::array::from_fn(|i| {
            gap(a.channels[i], b.channels[i], c.channels[i]) * ONE / divisor
        });
        let [left, top, right, bottom] = state.clip.map(i64::from);
        for y in a.y.max(0).max(top)..c.y.min(512).min(bottom + 1) {
            let segment = if y < b.y { (a, b) } else { (b, c) };
            let ((start, end), (far, other)) = if width > 0 {
                (segment, (a, c))
            } else {
                ((a, c), segment)
            };
            let edge = start.x_at(end, y);
            let x0 = ((edge + ONE - 1) >> 16).max(left).max(0);
            let x1 = ((far.x_at(other, y) + ONE - 1) >> 16)
                .min(right + 1)
                .min(1024);
            if x0 >= x1 {
                continue;
            }
            let channels = start.row(end, y);
            let seed: [i64; 5] = std::array::from_fn(|i| {
                channels[i]
                    + ONE / 2
                    + ((((x0 * ONE - edge) as i128) * i128::from(gradient[i])) >> 16) as i64
            });
            for x in x0..x1 {
                let sample_at =
                    |i: usize| ((seed[i] + (x - x0) * gradient[i]) >> 16).clamp(0, 255) as u8;
                let rgb = if state.gouraud {
                    [2, 3, 4].map(sample_at)
                } else {
                    vertices[0].rgb
                };
                let sample = state.texture.map(|t| self.fetch(t, [0, 1].map(sample_at)));
                let at = [x as usize, y as usize];
                self.fragment(state, at, rgb, sample, observe);
            }
        }
    }
    pub(crate) fn draw_rectangle(
        &mut self,
        mut state: Draw,
        origin: Vertex,
        size: [u16; 2],
        observe: &mut impl FnMut([usize; 2], Pixel),
    ) {
        state.dither = false;
        let [left, top, right, bottom] = state.clip.map(i32::from);
        let [ox, oy] = [0, 1].map(|i| i32::from(origin.xy[i]) + i32::from(state.offset[i]));
        for y in oy.max(0).max(top)..(oy + i32::from(size[1])).min(512).min(bottom + 1) {
            for x in ox.max(0).max(left)..(ox + i32::from(size[0])).min(1024).min(right + 1) {
                let uv = [
                    origin.uv[0].wrapping_add((x - ox) as u8),
                    origin.uv[1].wrapping_add((y - oy) as u8),
                ];
                let sample = state.texture.map(|t| self.fetch(t, uv));
                self.fragment(state, [x as usize, y as usize], origin.rgb, sample, observe);
            }
        }
    }
    fn fragment(
        &mut self,
        state: Draw,
        at: [usize; 2],
        rgb: [u8; 3],
        sample: Option<Sample>,
        observe: &mut impl FnMut([usize; 2], Pixel),
    ) {
        let before = self.read(at);
        let outcome = if sample.is_some_and(|s| s.word == 0) {
            Outcome::Transparent
        } else if state.mask.test && before & 0x8000 != 0 {
            Outcome::Masked
        } else {
            self.pixel(state, at, rgb, sample.map(|s| s.word));
            Outcome::Written
        };
        observe(
            at,
            Pixel {
                before,
                after: self.read(at),
                sample,
                outcome,
            },
        );
    }
    fn pixel(&mut self, state: Draw, at: [usize; 2], rgb: [u8; 3], texel: Option<u16>) {
        let stp = texel.unwrap_or(0) & 0x8000;
        let raw = state.texture.is_some_and(|t| t.raw);
        let shade = if state.dither && (state.gouraud || texel.is_some()) {
            DITHER[at[1] % 4][at[0] % 4]
        } else {
            0
        };
        let mut color = 0;
        for (i, c) in rgb.into_iter().enumerate() {
            let shift = i * 5;
            let t = (texel.unwrap_or(0) >> shift) & 31;
            let value = if raw {
                t
            } else {
                let channel = if texel.is_some() {
                    (i32::from(t) * i32::from(c)) >> 4
                } else {
                    i32::from(c)
                };
                ((channel + shade).clamp(0, 255) >> 3) as u16
            };
            color |= value << shift;
        }
        if let Some(mode) = state.blend
            && (texel.is_none() || stp != 0)
        {
            color = mode.rgb555(self.read(at), color);
        }
        self.write(at, color | stp, state.mask);
    }
}
