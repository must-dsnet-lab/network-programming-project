# Rover 0.4.2 | Tianmen Mountain Delivery

[Release and downloads](https://github.com/must-dsnet-lab/network-programming-project/releases/tag/v0.4.2) · [Repository](https://github.com/must-dsnet-lab/network-programming-project) · [Source at v0.4.2](https://github.com/must-dsnet-lab/network-programming-project/tree/v0.4.2) · [Player guide](scripts/portable/START-HERE.txt)

A takes cement uphill. B drives downhill empty, passes A and collects the next load. A single host decides who can control each vehicle and when each cargo operation counts. This release pairs the Windows UE 5.9.0 client and Android 0.4.2 (version code 15). The simulation and LAN messages match the filmed course run. The public scene uses a graybox truck. Locally licensed cab art, mirrors and instrument details may differ. The original classroom presentation documents the earlier shared-rover milestone.

## Play without compiling

1. Download [Rover-Windows-x64-0.4.2.zip](https://github.com/must-dsnet-lab/network-programming-project/releases/download/v0.4.2/Rover-Windows-x64-0.4.2.zip). Extract the whole folder to a short, writable path on Windows x64. Read TERMS.txt. Start **Play-Windows.cmd** for UE or **Play-PySide6.cmd** for lighter graphics. A local single-player drive needs no sign-in. **Check-Setup.cmd** tests both menus and the OpenSSL executable.
2. For a two-device drive, also install [Rover-Android-arm64-0.4.2.apk](https://github.com/must-dsnet-lab/network-programming-project/releases/download/v0.4.2/Rover-Android-arm64-0.4.2.apk) on an ARM64 Android test device, API 24 or newer. The APK has a separate release signature. An earlier debug install may prevent an in-place update. Preserve existing data.
3. Run **Start-Accounts.cmd** first on the Windows machine and enter the IPv4 address of its private LAN interface. Leave this window open. Transfer only %LOCALAPPDATA%\Rover\Tianmen\Accounts\tianmen-accounts.json to the tablet. Import the profile in the tablet network account screen. Restart the Windows launcher if you opened it before the account service.
4. Register different test accounts. Host A on Windows in LAN mode and choose the short, normal delivery. Join B on the tablet with the six-digit code. Confirm both drivers are present. Park A in the assigned bay while B passes. B loads at the bottom and A unloads at the top. Check the final time and jobs on both screens.

If only a quick technical check is needed, use the automated drive below. The downloaded Windows runtime does not require an editor or a preinstalled Python environment. Source generation, a local simulated run and the physical tablet demonstration are separate checks.

## Build from the source

### 1. Python and the deterministic trip

The program files in this branch match the [v0.4.2 release commit](https://github.com/must-dsnet-lab/network-programming-project/commit/b294c1f6dd2ba8ad77c27ff5f22fc566834bbf2b). The course ZIP adds a verification folder with redacted observations and a file manifest.

Run PowerShell from the extracted directory containing `src` and `tests`. Choose a short path. Install Python 3.12 and OpenSSL 3 first. Put `openssl.exe` on PATH or set `ROVER_OPENSSL` to that executable's full path. The tested Windows interpreter was Python 3.12.10. Keep any Python environment and game output outside the source directory if comparing file hashes.

```powershell
$venv = Join-Path $env:TEMP 'rover-course-py312'
py -3.12 -m venv $venv
$py = Join-Path $venv 'Scripts\python.exe'
& $py -m pip install -r requirements.txt cryptography==51.0.1
$env:PYTHONPATH = Join-Path $PWD 'src'
& $py -B -X utf8 -m examples.demo_mountain_prototype --check
& $py -B -X utf8 -m examples.demo_mountain_prototype --check --delivery --role ab --route short --difficulty normal
```

If it is present, run the following integrity check from the extracted source root.

```powershell
if (Test-Path .\verification\verify.py) { & $py -B -X utf8 .\verification\verify.py }
```

On the verified Windows build the first check completed a 134 m road in 46.36 s. The second command simulates both roles without networking. Look for two serviced cargo flags and a passed delivery. The reference run took 240.5 s of simulated time with a 57.4 s wait. The filmed run took 379.32 s with a 91.54 s wait. The recorded players drove manually, so their times differ. To open the mountain application without the UE toolchain, run the following command and choose a single delivery. A local trip needs no account. The PySide6 edition can also join a LAN room.

```powershell
& $py -B -X utf8 -m examples.demo_mountain_prototype --delivery --edition pyside6
```

### 2. Run an account server from the source

1. On a reachable private LAN, choose the Windows computer's actual LAN IPv4 address. In the first PowerShell window, start the account service. Use a separate data directory and keep it intact through the trip.

```powershell
$ip = Read-Host 'Enter the LAN IPv4 address of this computer'
$accounts = Join-Path $env:LOCALAPPDATA 'RoverCourse\Accounts'
.\scripts\start_tianmen_accounts.ps1 -PythonExe $py -BindAddress $ip -DataDir $accounts
```

2. Keep the service running. In a second PowerShell window, set the Python and profile paths. Transfer only the generated public `tianmen-accounts.json` to the tablet. Import it in the network account screen. Use different accounts on the two devices. The service defaults to loopback if no LAN address is given. For the source workflow, always set the profile environment variable in the window that starts the client.

```powershell
$py = Join-Path $env:TEMP 'rover-course-py312\Scripts\python.exe'
$env:PYTHONPATH = Join-Path $PWD 'src'
$env:ROVER_TIANMEN_ACCOUNTS = Join-Path $env:LOCALAPPDATA 'RoverCourse\Accounts\tianmen-accounts.json'
```

3. Use the UE command below if the project is built. The PySide6 command above offers the same seat and room logic. On Windows select the LAN mode, host seat A, short route and normal difficulty. On the tablet select the LAN mode and enter the six-digit invitation as B. Verify both players appear before driving. Only share a live invitation with the intended participant.
4. A releases the parking brake with **P**, chooses a low speed band with **Shift**, drives with **W** and steers with **A/D**. Stop with **Space** and park in the bay with **P**. B releases the brake, selects a speed, steers with the wheel and passes A. At the lower supply station B must be fully inside, stopped and parked before loading. A then continues to the summit, parks and presses **E** in UE to unload. Both cargo flags are required.
5. Consult the room history. A disconnected seat can be parked without forfeiting an accepted cargo action. A voluntary exit uses a different transition. After a fault, restore the session, recover control when prompted, and deliberately release the brake.

By default the account service uses TCP 19476 with TLS. Room management uses TLS on TCP 19477 and 19478. Driving commands use UDP 19479 and 19480. Windows also uses an ephemeral loopback socket for the UE window. The host owns the simulation. An isolated network that blocks device-to-device traffic will prevent LAN play.

### 3. Build the UE 5.9 client for Windows

For the project files alone, choose a fresh directory outside this source tree.

```powershell
$prep = Join-Path $env:TEMP ('RoverPrep-' + [guid]::NewGuid().ToString('N'))
.\tools\tianmen_ue5\prepare_graybox.ps1 -PrepareOnly -TargetVersion 5.9 -Python $py -OutputRoot $prep
```

A full rebuild requires UE 5.9 for Windows with its editor and command-line build tools, MSVC with the Game Development with C++ workload, Windows SDK and ample disk space. The build script compiles a Development game, cooks the level, runs a headless collision check and archives the playable runtime. This configuration preserves the protocol and diagnostic switches used in the course checks. Choose a fresh directory. Supply the engine path explicitly because the original script also supports 5.8. The script exports the route, prepares the map, compiles and stages Win64, and checks the packaged level. Leave private-asset switches unset.

```powershell
$engine = Read-Host 'Enter the absolute path to the UE 5.9 installation'
$build = Read-Host 'Enter a fresh absolute build path outside the source tree'
.\tools\tianmen_ue5\prepare_graybox.ps1 -EngineRoot $engine -OutputRoot $build -Python $py -CompileJobs 3
$env:ROVER_TIANMEN_UE_GAME = Join-Path $build 'Build\Windows\TianmenGraybox\Binaries\Win64\TianmenGraybox.exe'
& $py -B -X utf8 -m examples.demo_mountain_prototype --delivery --edition ue5
```

Use the Python delivery entry point for LAN play. The stand-alone graybox executable opens the separate C++ driving trial. [Engine notes](docs/ue5-assets.md) describe historical configurations, including 5.8 and the local art workflow.

### 4. Build the Android player

Use a fresh writable directory outside the source tree on any local Windows drive. Provide Gradle 9.5.0, a JDK including keytool (tested with JetBrains Runtime 25), Android SDK platform 37 with `platforms/android-37.0/android.jar` and Python 3.12. The Gradle definition specifies AGP 9.3.3, Chaquopy 17.2.0, min SDK 24 and target 36. Dependencies must be available in cache or through the configured repositories. Run this in a separate PowerShell session.

```powershell
$python = Join-Path $env:TEMP 'rover-course-py312\Scripts\python.exe'
$settings = @{
  BuildRoot = Read-Host 'Fresh absolute build path outside the sources'
  Gradle = Read-Host 'Full path to gradle.bat'
  AndroidSdk = Read-Host 'Android SDK directory'
  JavaHome = Read-Host 'JDK directory'
  Python = $python
}
.\examples\android_tianmen_preflight\build.ps1 -Guest @settings
```

`-Guest` builds the full ARM64 player, including room hosting. Without that flag the script selects the smaller preflight app. The player output is `RoverTianmenDelivery-Android.apk` in BuildRoot. A fresh debug key will differ from the key used on the recorded tablet. Use a separate test device or the original authorized signing environment to preserve an existing installation.

For local installation use the signed debug output above. Maintainers can instead add the -UnsignedRelease switch to -Guest to produce RoverTianmenDelivery-Android-unsigned.apk, then sign and verify it with their own Android SDK apksigner. No signing key is part of the repository. In this release, the installable APK passed signature verification and all 115 embedded Python modules matched the corresponding compiled source.

### 5. Optional Windows launcher packaging

Use the same PowerShell session as step 1. Install Git for Windows with its OpenSSL distribution, or supply the OpenSSL executable and matching license using the switches in scripts/build_windows_desktop.ps1. Set the output directory to a new location. This builds the launcher and service. The UE runtime comes from step 3.

```powershell
& $py -m pip install -r scripts\requirements-windows-build.txt
$dist = Read-Host 'Fresh absolute directory for the launcher'
.\scripts\build_windows_desktop.ps1 -MountainDelivery -PythonExecutable $py -WorkDirectory "$dist\work" -OutputDirectory "$dist\desktop"
& "$dist\desktop\RoverMountainDelivery\RoverMountainDelivery.exe" --edition pyside6 --check-menu
```

To assemble a ZIP, place the Rover MIT, Python, PyInstaller, LGPLv3 and GPLv3 notices in a separate folder. Name them Rover-MIT.txt, Python.txt, PyInstaller.txt, LGPL-3.0.txt and GPL-3.0.txt. Use the notices for the versions you built. The release also ships these texts under Notices. Set $build to the UE output root from step 3.

```powershell
$notices = Read-Host 'Absolute directory containing the five license texts'
& $py -B scripts\package_course.py --desktop "$dist\desktop\RoverMountainDelivery" --game "$build\Build\Windows" --notices $notices --output "$dist\Rover-Windows-x64-0.4.2.zip"
```

### 6. Run the automated checks

Run the focused checks, then discovery. Native OpenGL support is checked separately on the Windows platform. The focused tests overlap discovery.

```powershell
$env:QT_QPA_PLATFORM = 'offscreen'
& $py -B -X utf8 -m unittest tests.test_tianmen_ue_process tests.test_tianmen_ue_lan tests.test_tianmen_ue_dual -q
& $py -B -X utf8 -m unittest discover -s tests -t . -q
$env:QT_QPA_PLATFORM = 'windows'
& $py -B -X utf8 -m unittest tests.test_mountain_gpu_renderer -q
```

With $env:ROVER_TIANMEN_UE_GAME set as in step 3, these checks exercise a mixed client pair and two UE clients on one computer.

```powershell
$checks = Join-Path $env:TEMP ('RoverChecks-' + [guid]::NewGuid().ToString('N'))
& $py -B -X utf8 -m tests.check_tianmen_ue_mixed --game $env:ROVER_TIANMEN_UE_GAME --output "$checks\Mixed" --invite-code
& $py -B -X utf8 -m tests.check_tianmen_ue_shared --game $env:ROVER_TIANMEN_UE_GAME --output "$checks\Shared" --invite-code
```

[Recorded build and test results](docs/verification.md#rover-042) · [Published checksums](https://github.com/must-dsnet-lab/network-programming-project/releases/download/v0.4.2/SHA256SUMS.txt)

## Code map

| Feature | Entry point |
| --- | --- |
| Account TLS, invitations and event persistence | `src/rover/vehicle/tianmen_accounts.py`, `tianmen_invite_codes.py`, `tianmen_room_archive.py` |
| Authority, watchdog and the two seats | `src/rover/vehicle/control_guard.py`, `mountain_remote.py` |
| LAN session and the UE process | `src/rover/desktop/mountain_lan_client.py`, `tianmen_ue_lan.py`, `tianmen_ue_peer.py` |
| C++ client | `tools/tianmen_ue5/Source/TianmenGraybox/Private/TianmenDeliveryLink.cpp` |
| Tablet Java UI and Python bridge | `examples/android_tianmen_preflight/app/src/main/` |
| Passing, cargo and contact | `src/rover/core/mountain_traffic.py`, `tianmen_surface.py`, `tianmen_support.py` |
| Verification | `tests/`, [reproduction commands](#6-run-the-automated-checks) |

Project history under docs/ records previous test conditions, including version 0.3.3, the older UE 5.8 setup and local development paths. For this release use the explicit paths and switches above. All service data, tokens, recorded accounts, credentials and raw experiment logs stay off the public release.
