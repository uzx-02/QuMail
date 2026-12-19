"""Stage the existing native Android project separately, keeping JNI namespace intact."""
import argparse
import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory

APP = Path(__file__).resolve().parents[2] / "QuMail_App"
DEST = Path(__file__).resolve().parents[1] / "dist" / "InteropTest"


def replace(path, before, after):
    source = path.read_text(encoding="utf8")
    if source.count(before) != 1:
        raise RuntimeError(f"Unexpected project layout in {path.name}")
    path.write_text(source.replace(before, after), encoding="utf8")


def stage(target, client):
    if not re.fullmatch(r"[0-9]+-[a-z0-9]+\.apps\.googleusercontent\.com", client):
        raise ValueError("Set EXPO_PUBLIC_TEST_ANDROID_CLIENT_ID to the Android test client ID")
    # Expo already includes the bridge module. Skip only identical app copies.
    source = APP / "android"
    module = APP / "modules/android-bridge/android/src/main"
    skip = shutil.ignore_patterns(".gradle", ".kotlin", "build", ".cxx")

    def ignore(directory, names):
        excluded = skip(directory, names)
        for name in names:
            path = Path(directory) / name
            if path.is_relative_to(source / "app/src/main") and (
                name.startswith("CryptoBridge") and name.endswith(".kt") or name == "libqumail_crypto.so"
            ):
                other = module / path.relative_to(source / "app/src/main")
                if other.is_file():
                    if path.read_bytes() != other.read_bytes():
                        raise RuntimeError(f"Bridge mismatch: {name}")
                    excluded.add(name)
        return excluded

    shutil.copytree(source, target, dirs_exist_ok=True, ignore=ignore)
    app = target / "app"
    replace(app / "build.gradle", "applicationId 'com.qumail'", "applicationId 'com.qumail.test'")
    main = app / "src/main"
    replace(main / "res/values/strings.xml", ">QuMail<", ">QuMail Test<")
    manifest = main / "AndroidManifest.xml"
    replace(manifest, 'android:scheme="qumail"', 'android:scheme="qumail-test"')
    replace(manifest, 'android:scheme="com.qumail"', 'android:scheme="com.qumail.test"')
    original, = re.findall(r'com\.googleusercontent\.apps\.[\w-]+', manifest.read_text())
    replace(manifest, original, "com.googleusercontent.apps." + client.split(".")[0])
    for name in ("ic_launcher", "ic_launcher_round"):
        replace(manifest, "@mipmap/" + name + '"', '@drawable/qumail_test"')
    (main / "res/drawable/qumail_test.xml").write_text("""<vector xmlns:android="http://schemas.android.com/apk/res/android"
 android:width="48dp" android:height="48dp" android:viewportWidth="48" android:viewportHeight="48">
 <path android:fillColor="#075985" android:pathData="M0,0H48V48H0Z"/>
 <path android:strokeColor="#FFFFFF" android:strokeWidth="2" android:pathData="M8,13H40V35H8Z M8,13L24,25L40,13"/>
 <path android:fillColor="#FBBF24" android:pathData="M27,26H48V48H27Z"/>
 <path android:fillColor="#082F49" android:pathData="M31,30H44V33H39V44H36V33H31Z"/>
</vector>""")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    output = parser.add_mutually_exclusive_group()
    output.add_argument("--usability", action="store_true", help="Keep the verified interop APK intact")
    output.add_argument("--sync", action="store_true", help="Write the incremental sync candidate separately")
    output.add_argument("--private-mailbox", action="store_true")
    args = parser.parse_args()
    if args.private_mailbox:
        DEST = DEST.parent / "PrivateMailboxTest"
    elif args.sync:
        DEST = DEST.parent / "IncrementalSyncTest"
    elif args.usability:
        DEST = DEST.parent / "AndroidUsabilityTest"
    with TemporaryDirectory(dir=APP, prefix="qt-", ignore_cleanup_errors=True) as temp:
        project = Path(temp)
        stage(project, os.environ.get("EXPO_PUBLIC_TEST_ANDROID_CLIENT_ID", ""))
        subprocess.run([str(project / "gradlew.bat"), "--no-daemon",
                        "-PreactNativeArchitectures=arm64-v8a,x86_64", ":app:assembleRelease"],
                       cwd=project, check=True)
        DEST.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(project / "app/build/outputs/apk/release/app-release.apk", DEST / "QuMail-Test.apk")
