# Dependency inventories

Install [Syft](https://github.com/anchore/syft/releases) on PATH. Run the following from the repository root with PowerShell 7.

```powershell
./tools/generate_sbom.ps1 -OutputDirectory C:\Temp\QuMail-SBOM
```

Verified with Syft 1.58.0. The script includes npm development dependencies and checks that all eight CycloneDX JSON files contain components. It reads the runtime and development Python locks separately, the three npm locks and the three Cargo locks. It does not run project code or install packages.

These are dependency inventories. They can include build tools and platform-specific packages. They do not attest to the contents of a shipped APK, DLL, executable or operating system. Review inventories before sharing and keep generated files outside Git.
