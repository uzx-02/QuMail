# Prepare a research preview

This is a checklist, not a published release. Windows files currently have no publisher signature. The Android test build has no verified production signing identity. Android requires a signature even for testing. Never distribute an unsigned APK or describe a debug signature as a verified release.

## Windows

1. Complete the [contributor setup and tests](docs/contributor/README.md) and [group registration](docs/group-admin/README.md). Use a clean checkout. Keep your Google desktop configuration outside Git.
2. Package from QuMail in PowerShell (unverified). Do not bundle a Google registration. Verify first launch in an empty profile. Use an isolated build environment with PyInstaller installed.

```powershell

.\.venv\Scripts\python.exe -m pip install pyinstaller
Push-Location frontend
npm.cmd run build
Pop-Location
.\.venv\Scripts\python.exe -m PyInstaller QuMail.spec
```

3. Check the full QuMail-Test-App folder (unverified). If the manifest lists runtime DLLs, copy those matching files from bin beside the bundled provider executables. Run the packaged QuMail-Test.exe with --check-provider on a separate clean computer. Stop on any failed check. ZIP the whole folder. Do not share the executable alone.

## Android — advanced custom build by group admins only (unverified)

1. Set up Android Studio, the SDK and the [native libraries](QuMail_App/README.md#build-the-jni-libraries-unverified). Use a disposable checkout. Replace both example values with your group's settings before generating the Android project.
2. From the repository root run the commands below. The build-time directory setting cannot be changed on the phone.

```powershell
$env:EXPO_PUBLIC_DIRECTORY_URL = 'https://directory.example.org'
$env:EXPO_PUBLIC_TEST_ANDROID_CLIENT_ID = 'your-android-client-id'
Set-Location QuMail_App
npm.cmd ci
npx expo prebuild --platform android
Set-Location ../QuMail
.\.venv\Scripts\python.exe tools/build_android_test.py
```

3. Check dist/InteropTest/QuMail-Test.apk with Android SDK apksigner verify --print-certs. Confirm the package and signing fingerprint match Google registration. Stop if unsigned or mismatched. Test on a real phone.

## Publish only after approval (unverified)

1. From the root, follow [SBOM instructions](docs/security/SBOM.md). An SBOM is a list of software components. Attach all eight reviewed inventories to the release. Never attach raw scans.
2. Publish only the general Windows ZIP. If offering Android, distribute the signed APK and checksum separately to your group. Stage the files in C:\Temp\QuMail-release. From that folder run `Get-FileHash -Algorithm SHA256 -Path *.zip,*.apk | Select-Object Hash,@{Name='File';Expression={Split-Path -Leaf $_.Path}} | Export-Csv checksums.csv -NoTypeInformation`. Attach checksums.csv and confirm the values separately with members.
3. Review the changelog and confirm the repository is clean. A tag names an exact commit. After approval use `git tag -a vX.Y.Z -m "QuMail preview"` with the agreed version. Publish only reviewed files. Coordinate clients and Worker updates. Older enrollment proofs are incompatible.
