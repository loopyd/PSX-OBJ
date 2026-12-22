use crate::{Draw, InvalidTransfer, Mask, Vertex, Vram};

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Order {
    Recorded,
    OrderingTable,
    Synthesized,
}

pub enum Command {
    Upload {
        at: [u16; 2],
        size: [u16; 2],
        words: Box<[u16]>,
        mask: Mask,
    },
    Copy {
        from: [u16; 2],
        to: [u16; 2],
        size: [u16; 2],
        mask: Mask,
    },
    Rectangle(Draw, Vertex, [u16; 2]),
    Triangle(Draw, [Vertex; 3]),
    Quad(Draw, [Vertex; 4]),
}

pub struct Sequence {
    origin: Order,
    commands: Vec<Command>,
}

impl Sequence {
    pub fn recorded(commands: Vec<Command>) -> Self {
        Self {
            origin: Order::Recorded,
            commands,
        }
    }

    /// Buckets are supplied in traversal order. Each bucket contains its linked
    /// list in execution order, including any intervening VRAM transfers.
    pub fn table(buckets: Vec<Vec<Command>>) -> Self {
        Self {
            origin: Order::OrderingTable,
            commands: buckets.into_iter().flatten().collect(),
        }
    }

    /// Unrecorded camera packets use a stable far-to-near depth estimate.
    pub fn synthesized(mut entries: Vec<(i32, Command)>) -> Self {
        entries.sort_by_key(|(z, _)| std::cmp::Reverse(*z));
        Self {
            origin: Order::Synthesized,
            commands: entries.into_iter().map(|(_, cmd)| cmd).collect(),
        }
    }

    pub fn origin(&self) -> Order {
        self.origin
    }

    pub fn start<'a>(&'a self, initial: &Vram) -> Replay<'a> {
        Replay {
            sequence: self,
            vram: initial.clone(),
            next: 0,
        }
    }
}

#[derive(Clone)]
pub struct Replay<'a> {
    sequence: &'a Sequence,
    vram: Vram,
    next: usize,
}

impl Replay<'_> {
    pub fn surface(&self) -> &Vram {
        &self.vram
    }
    pub fn position(&self) -> usize {
        self.next
    }

    pub fn step(&mut self) -> Result<bool, InvalidTransfer> {
        self.advance(&mut |_, _| {})
    }

    pub fn trace(mut self, at: [usize; 2]) -> Result<Vec<(usize, crate::Pixel)>, InvalidTransfer> {
        if at[0] >= 1024 || at[1] >= 512 {
            return Err(InvalidTransfer);
        }
        let mut trace = Vec::new();
        loop {
            let index = self.position();
            if !self.advance(&mut |xy, pixel| {
                if xy == at {
                    trace.push((index, pixel))
                }
            })? {
                break;
            }
        }
        Ok(trace)
    }

    fn advance(
        &mut self,
        observe: &mut impl FnMut([usize; 2], crate::Pixel),
    ) -> Result<bool, InvalidTransfer> {
        let Some(command) = self.sequence.commands.get(self.next) else {
            return Ok(false);
        };
        match command {
            Command::Upload {
                at,
                size,
                words,
                mask,
            } => self.vram.upload(*at, *size, words, *mask)?,
            Command::Copy {
                from,
                to,
                size,
                mask,
            } => self.vram.copy(*from, *to, *size, *mask)?,
            Command::Rectangle(draw, origin, size) => {
                self.vram.draw_rectangle(*draw, *origin, *size, observe)
            }
            Command::Triangle(draw, vertices) => self.vram.draw_triangle(*draw, *vertices, observe),
            Command::Quad(draw, vertices) => self.vram.draw_quad(*draw, *vertices, observe),
        }
        self.next += 1;
        Ok(true)
    }

    pub fn finish(mut self) -> Result<Vram, InvalidTransfer> {
        while self.step()? {}
        Ok(self.vram)
    }
}
