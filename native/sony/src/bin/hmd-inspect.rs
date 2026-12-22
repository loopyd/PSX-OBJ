use psx_sony::hmd;
use std::{
    env,
    fs::File,
    io::{self, Read, Write},
    process::ExitCode,
};

fn inspect() -> Result<(), String> {
    let path = env::args_os().nth(1).ok_or("usage: hmd-inspect FILE")?;
    let mut bytes = Vec::new();
    File::open(path)
        .and_then(|file| file.take((32 << 20) + 1).read_to_end(&mut bytes))
        .map_err(|e| e.to_string())?;
    if bytes.len() > 32 << 20 {
        return Err("HMD exceeds 32 MiB".into());
    }
    let model = hmd::decode(&bytes).map_err(|e| format!("{e:?}"))?;
    model
        .coverage(&mut io::stdout().lock())
        .and_then(|()| io::stdout().flush())
        .map_err(|e| e.to_string())
}

fn main() -> ExitCode {
    match inspect() {
        Ok(()) => ExitCode::SUCCESS,
        Err(reason) => {
            eprintln!("{reason}");
            ExitCode::FAILURE
        }
    }
}
