#![allow(dead_code)]
include!("provider.rs");
use serde_json::{json, Value};

fn run() -> Result<()> {
    let mut request = String::new();
    std::io::stdin().read_line(&mut request)?;
    let v: Value = serde_json::from_str(&request)?;
    let bytes = |field: &str| -> Result<Vec<u8>> { Ok(serde_json::from_value(v[field].clone())?) };
    let output = match v["op"].as_str() {
        Some("generate") => {
            let cert = generate("trial@example.invalid")?;
            check_certificate(&cert)?;
            let mut parts = vec![Vec::<u8>::new(); 6];
            use sq::crypto::mpi::PublicKey;
            for k in cert.keys() {
                match k.key().mpis() {
                    PublicKey::MLDSA65_Ed25519 { eddsa, mldsa } => {
                        let i = if k.key().fingerprint() == cert.fingerprint() { 0 } else { 2 };
                        parts[i] = eddsa.to_vec();
                        parts[i + 1] = mldsa.to_vec();
                    }
                    PublicKey::MLKEM768_X25519 { ecdh, mlkem } => {
                        parts[4] = ecdh.to_vec();
                        parts[5] = mlkem.to_vec();
                    }
                    _ => bail!("unexpected algorithm"),
                }
            }
            json!({"public": public(&cert)?, "secret": secret(&cert)?, "parts": parts})
        }
        Some("seal") => json!(sq_seal(PROFILE, &Cert::from_bytes(&bytes("secret")?)?,
                                     &[bytes("recipient")?], &bytes("body")?)?),
        Some("open") => json!(sq_open(PROFILE, &Cert::from_bytes(&bytes("secret")?)?,
                                     &bytes("sender")?, &bytes("packet")?)?),
        _ => bail!("invalid test operation"),
    };
    serde_json::to_writer(std::io::stdout(), &output)?;
    Ok(())
}

fn main() -> Result<()> {
    std::thread::Builder::new().stack_size(8 << 20).spawn(run)?.join().unwrap()
}

