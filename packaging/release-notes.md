**TurboCAT 4, fifth test release**: the 1994–96 Amiga disk cataloguer, back for
Windows, macOS and Linux, with TurboView to search your collection on a real or emulated Amiga.

## New in beta 5

- **Your applications, wherever they are**: Utilities › By application finds about 280 well-known Amiga
  programs (Deluxe Paint, AMOS, ProTracker, Directory Opus…) by their program files, on utility and cover
  disks, in archives and inside hard disk images. Each is shown with its own Workbench icon, its versions and
  where every copy is.
- **The 100 best-known Amiga games**: see how many you have, in Games › By game. No internet needed.
- **Box art**: choose Box art there for a wall of game boxes, fetched as you scroll. Choose a game to see its
  box, title screen and an in-game shot. No account needed.
- **A tidier Games list**: copy and utility disks no longer get in, games such as Magic Pockets are no longer
  left out, and SimCity 2000 is no longer mixed up with SimCity.
- **TurboView opens big collections much sooner, and says what it's doing**: the first disks show quickly,
  the bottom line shows how far a search has got, and typing, a click or a key stops it. Searching every
  file name shows its progress and takes about half the time.
- **Fixed**: TurboCAT could close without a word when you chose a game, at some window sizes; and two hard
  disk images with the same file name are no longer shown as one.

Beta 4 was never published; its changes are in this list.

## New in beta 3 (27 December)

- **Every game in one list**: Games › By game shows each game once, with its picture, year, maker and
  where your copies are, whether on floppies, in WHDLoad archives or inside a hard disk image. An
  A–Z strip jumps through the titles.
- **Add missing ADF(s)…**: for a set with a missing or damaged disk, TurboCAT looks for a good copy in
  your collection, checks any file you offer it, and says plainly whether it will do.
- **Hard disk images**: PFS3 disks such as AmigaVision are now read, with their games and music.
  Play starts the whole disk, or one AmigaVision game straight from the list. AGS set-ups work too.
- **WinUAE on Linux**: TurboCAT finds the new Linux version of WinUAE and offers it beside Amiberry
  and FS-UAE.
- **Name your own disks** (F2): the name shows in the list, in searches and in TurboView, and stays
  with the disk if you move the file.
- **Where I keep it** (Ctrl+L): note where the real floppy is, such as "Box 3, no. 12". Search for the
  box to see what's in it, on the PC or in TurboView on the Amiga.
- **Show in folder** now opens the folder with the file picked out.
- **Music player**: rewind, fast forward, and add a tune to your favourites while it plays.
- **More room for the list**, a new app icon, and fixes for freezes on very big disks and for
  "database is locked" during a scan.

## Also new if you have beta 1

Beta 2 was never published, so its changes are in this release:
- **Find out about your games**: genre, maker, year and a short description from Wikidata and
  Wikipedia, with links to Hall of Light, Lemon Amiga and MobyGames.
- **Big collections** (tried on one of 78,000 items) open almost three times quicker, use far less
  memory, and no longer freeze during a long scan.
- **Pictures found online now show**, and TurboView is brought up to date after each scan.
- **Windows**: picking a disk now shows its details.

Everything that changed: [CHANGELOG.md](https://github.com/davidhill99/TurboCAT4/blob/main/CHANGELOG.md).
Upgrading from beta 1: just install over it; your catalogue is kept (and backed up first).

*Deutsch: [LIESMICH.md](https://github.com/davidhill99/TurboCAT4/blob/main/LIESMICH.md)*

## Which file?

| You have | Download |
|---|---|
| Windows 10 or 11 | `TurboCAT-…-Windows-Setup.exe` (installs for you only, no admin rights), or the `…-Windows-portable.zip` |
| A Mac with Apple Silicon (M1 or later) | `TurboCAT-…-macOS-AppleSilicon.dmg` |
| An older Intel Mac | `TurboCAT-…-macOS-Intel.dmg` |
| Linux (64-bit) | `TurboCAT-…-x86_64.AppImage`: make it executable and run it |

The packages aren't signed yet, so the first time:
- **Windows** says "Windows protected your PC": click **More info › Run anyway**.
- **macOS** says it can't check the app: **right-click the app › Open**.

Everything TurboCAT needs is inside (7-Zip for LHA, xdms for DMS, libopenmpt for music). To play
disks you also need an emulator (WinUAE, FS-UAE or Amiberry) and Kickstart ROMs:
**Help › Check setup** explains both.

`SHA256SUMS.txt` lists each file's checksum.

## Testers wanted

This is a beta: please tell me what works and what doesn't.
- **On a real Amiga**: Tools › TurboView on a real Amiga… makes two TurboView floppies (for a Gotek
  or real disks). The [tester's checklist](https://github.com/davidhill99/TurboCAT4/blob/main/docs/testing-turboview-on-a-real-amiga.md)
  says what to try; report with Help › How TurboView went on your Amiga…
- **On Windows and macOS**: I develop on Linux, so every report from these helps.
- **Translators**: a German version (and others) is planned.

Report with **Help › Report a problem…** in TurboCAT, on
[GitHub Issues](https://github.com/davidhill99/TurboCAT4/issues), or by email to tcpturbocat@gmail.com.

What's in this release: [CHANGELOG.md](https://github.com/davidhill99/TurboCAT4/blob/main/CHANGELOG.md).
TurboCAT is free software (GPL-3.0-or-later). If it's helped you:
[ko-fi.com/tcpturbocat](https://ko-fi.com/tcpturbocat)
