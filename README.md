# AOD Balancer 6.4

An unofficial Windows balance editor for Age of Darkness: Final Stand.

## Run from source

Install Python 3 with the Windows Python launcher and Tkinter. Double-click
`AOD_Balancer.bat` at the repository root. Keep the launcher beside the
`Source` directory. The first setup uses your installed game files and may
download verified third-party tools.

See the [user guide](Source/README.txt) for setup, editing, multiplayer
compatibility, backups and mod installation. Close the game before installing
a PAK.

## Run the offline tests

From the repository root in PowerShell, run

```powershell
Set-Location Source
py -3 -m unittest discover
```

## Build the Windows executable

Use x64 Python 3.11 through 3.13 and run `Source\Build_Windows_EXE.bat`.
The build prepares the tool bundle and writes the unsigned executable to
`Source\dist`. Test the executable before distributing it.

The repository excludes generated bundles, build environments, game assets
and compiled outputs. See [third-party notices](Source/THIRD_PARTY_NOTICES.txt)
before redistributing any tools.
