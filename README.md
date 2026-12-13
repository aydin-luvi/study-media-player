<div align="center">

<img src="assets/app_icon.png" alt="Study Media Player icon: an owl with a monocle on a golden branch" width="128">

# Study Media Player

### A free video and audio player for learning from recorded lessons

**English** · [Türkçe](README.tr.md)

[![License: GPL v3](https://img.shields.io/badge/License-GPLv3-red.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)](https://www.python.org/downloads/)
[![Windows · macOS · Linux](https://img.shields.io/badge/runs%20on-Windows%20·%20macOS%20·%20Linux-lightgrey.svg)](#-install-and-start)
[![Engine: VLC](https://img.shields.io/badge/engine-VLC-orange.svg)](https://www.videolan.org/vlc/libvlc.html)

![The player with the list of lessons and the notes panel](docs/screenshots/player.png)

</div>

## What is it?

You have folders full of videos: recorded lectures, tutorials, documentaries, films, podcasts,
even your own videos from years ago. A normal video player plays one file and forgets
it. **Study Media Player turns a folder into a course you can follow from start to finish:**

- it remembers **where you stopped in every lesson** and shows how much of the course you have done;
- you write **notes tied to the exact moment** of the video (click a note to jump back there);
- one key (`Alt+S`) **captures the slide** on screen into your notes, and you can draw on it;
- you keep **notebooks** for each course, and **export** everything: a document for your word
  processor, notes for your note-taking app, flash cards, Markdown or a web page.

It works **offline**: no account, no advertising, no statistics, nothing is sent anywhere. It is
free and open-source software, and it runs on **Windows, macOS and Linux**.

<p align="center">
  <img src="docs/screenshots/note_demo.gif" alt="A note being written: Alt+S captures the slide, the note is typed, Ctrl+Enter saves it at the moment of the lesson" width="100%"><br>
  <em>Capture the slide, type a note, save it at this moment of the lesson</em>
</p>

---

**Contents:** [Features](#-features) ·
[Why not a normal player?](#-why-not-just-a-normal-video-player) ·
[Install and start](#-install-and-start) (
[Windows](#windows-10-and-11) ·
[Mac](#macos) ·
[Linux](#linux) ) ·
[First steps](#-first-steps) ·
[Questions](#-questions-and-answers) ·
[Your data and backups](#-your-data-where-it-is-kept-and-how-it-is-backed-up) ·
[Keyboard shortcuts](#-keyboard-shortcuts) ·
[Update or remove](#-update-or-remove-the-player) ·
[Problems?](#-if-something-does-not-work) ·
[For developers](#-for-developers) ·
[License](#-license)

---

## ✨ Features

**Watch**
- **Courses from folders.** Import a folder once; new files are picked up with *Sync*. Every
  lesson shows its progress, a thumbnail and how many notes it has.
- **Continue where you left off.** When the player starts, your last lesson is ready, paused
  where you stopped (or the next lesson if you finished it). Press `Space`.
- **Speed from 0.25× to 4×** without the "chipmunk" voice: one click for every quarter step,
  a fine slider, and keys to change it while you watch. The speed stays until you change it.
- **Subtitles under your control**: the ones inside the video or next to it, or any subtitle
  file you add; switch them off or change the language with `V`, move them earlier or later
  with `Z` / `X` when they do not match the voice, and pick the characters of older files
  (Turkish, Cyrillic, …). Each lesson keeps its own file and timing.
- **Sharp on any screen**, including scaled laptop displays. Media keys and Bluetooth headset
  buttons work, also while the player is in the background (Windows and Linux).
- **In English or Turkish**: the player follows your computer's language; **⚙️ Settings →
  🌐 Language** changes it.

**Take notes**
- **Timestamped notes**: click a note's time to jump back to that moment. `Alt+S` captures the
  current frame as a slide; a note can hold several slides.
- **Notebooks**: as many as you like per course, with pasted or dropped pictures. Keys `1`–`9`
  open a small bar over the video that adds a line to notebook 1–9 without stopping the lesson.
- **Notes Hub** (`W`): all notes of the lesson or the whole course, search, slides and
  notebooks side by side.
- **Drawing on slides**: lines, levels, arrows, zones, boxes and text (built for chart-heavy
  lessons such as trading or statistics, useful for any slide).
- **Exports**: a course document for word processors (`.odt`, the standard OpenDocument format,
  with real headings and the original pictures); Markdown with callouts and wiki links for
  note-taking apps that keep notes as files; notes copied to paste into a note app; flash cards
  (`.tsv`) for flashcard programs; plain Markdown, printable HTML and JSON.

**Keep it safe**
- **Automatic backups** every time the player starts, a safety backup before every risky
  action, and an optional **second copy on a USB stick or in a cloud folder**.
- **You choose where your study data is kept** (or keep the recommended standard place), and you
  can move it later with one button. Details: [Your data](#-your-data-where-it-is-kept-and-how-it-is-backed-up).

<p align="center">
  <img src="docs/screenshots/notes_hub.png" alt="Notes Hub: the course timeline and the notebooks" width="85%"><br>
  <em>Notes Hub: the course timeline and the notebooks</em>
</p>
<br>
<p align="center">
  <img src="docs/screenshots/course_grid.png" alt="The course grid with progress" width="85%"><br>
  <em>The course grid with progress</em>
</p>
<br>
<p align="center">
  <img src="docs/screenshots/slide_studio.png" alt="Drawing on a captured slide: a box, an arrow, a level and labels" width="85%"><br>
  <em>Drawing on a captured slide: a box, an arrow, a level and labels</em>
</p>
<br>
<p align="center">
  <img src="docs/screenshots/speed_panel.png" alt="The speed panel" width="240"><br>
  <em>The speed panel</em>
</p>
<br>
<p align="center"><sub>The screenshots show a made-up sample course.</sub></p>

---

## 🤔 Why not just a normal video player?

A normal player is made for watching a file. Study Media Player plays your files just as well –
it uses the VLC engine, so it opens MP4, MKV, MP3 and the rest – and adds what you need to *work
through* many of them:

- **Courses and progress.** Every lesson keeps its own place and progress, the course shows how
  much you have done, and the player opens where you stopped.
- **Notes at the exact moment**, with the slide that was on screen, so every note leads back to
  the point of the lesson it is about.
- **Notebooks and exports.** Your notes leave the player as a document, as flash cards or as
  notes for your note-taking app.
- **Nothing to sign up for.** It works offline, and your notes stay on your computer.

It is still a good everyday player: open any video or audio file with it (*Open with*, or drag
the file onto the window), and the other files in that folder are lined up after it. It
remembers where you stopped in each of them.

---

## 🚀 Install and start

Download the player, unpack it and start it – the steps for your system are below. The first
start sets up what the player needs (about 150 MB, once, after asking); later starts are quick.

The player also uses **[VLC](https://www.videolan.org/vlc/)** and
**[Python](https://www.python.org/downloads/)**, both free. If your computer does not have them
yet, the first start tells you and opens the download page.

It runs on **Windows 10 / 11** (64-bit), **macOS 14 or newer** and **Linux**. Something not
working? See [Problems?](#-if-something-does-not-work) or open an *Issue* on this page.

### Windows 10 and 11

**1. Download.** At the top of this page, click the green **`<> Code`** button, then **Download
ZIP**. Open your *Downloads* folder, right-click the ZIP file, choose **Extract All…** and click
**Extract**. You can move the folder anywhere you like (for example to *Documents*).

**2. Start.** Open the folder and double-click **`start-windows.bat`** (it may be shown as
*start-windows*).
- If Windows warns you – a blue window *"Windows protected your PC"* (click **More info**, then
  **Run anyway**) or a *"Security Warning"* (click **Run**) – that is normal for programs from the
  internet that are not from a large company.
- A black window opens and asks a few questions. Answer with one key: **Y** for yes, **N** for no.
- If Python or VLC is not installed yet, it says so and offers to open the download page. Install
  it (the normal settings are fine), then double-click `start-windows.bat` again.
- *"Download and set them up now?"* – press **Y**, and wait a few minutes the first time.
- *"Add Study Media Player to the Start menu, the desktop and Open with?"* – press **Y**: then you
  start the player like any other program. (This changes only your own Windows account.)
- The player asks where to keep your study library. The recommended choice is right for almost
  everyone: click **Start**.

**Next time:** double-click the owl on the desktop, or type *Study Media Player* in the Start
menu (right-click it there → **Pin to taskbar** to keep it in the taskbar). Without the shortcuts,
double-click `start-windows.bat` again.

**Open videos with it:** right-click a video → **Open with** → **Study Media Player**. To use it for
every video of that type: **Open with** → **Choose another app** → **Study Media Player** →
**Always**, or in the player: **Settings** → *Start Menu, Desktop & Open With* → **Make It the
Default Player…**. A folder of lessons: right-click it → **Open in Study Media Player** (on
Windows 11 under **Show more options**). The shortcuts and *Open with* can be switched on and off
in that part of **Settings** at any time.

**Moving or removing it:** after moving the player's folder, start it once with
`start-windows.bat` from its new place; the shortcuts then follow it. To remove the player, first
go to Windows **Settings** → **Apps** → **Installed apps** → **Study Media Player** → **Uninstall**
(it removes the shortcuts and *Open with*, never your study library), then delete the folder.

### macOS

**1. Download.** At the top of this page, click the green **`<> Code`** button, then **Download
ZIP**. In *Downloads*, double-click the ZIP file to unpack it. Move the folder wherever you like
(for example to *Documents*).

**2. Start.** Open the folder and double-click **`start-macos.command`**.
- macOS may answer *"“start-macos.command” Not Opened – Apple could not verify…"* (it says this
  about every file from the internet that is not from a registered developer). Click **Done**,
  open **System Settings → Privacy & Security**, scroll down to the message about
  `start-macos.command` and click **Open Anyway**, then confirm. (On macOS 14:
  right-click the file → **Open** → **Open**.)
- If Python or VLC is not installed yet, the Terminal window says so and offers to open the
  download page. Install it (VLC: drag it into the **Applications** folder, open it once from
  there and confirm), then double-click `start-macos.command` again.
- *"Download and set them up now?"* – press **Enter** for yes. Wait until the player opens (a few
  minutes the first time). You can then close the Terminal window.
- *"Add Study Media Player to your Applications folder?"* – press **Enter** for yes. A Finder
  window then shows the app with the owl: drag it to the Dock to keep it there.
- The player asks where to keep your study library. The recommended choice is right for almost
  everyone: click **Start**.

If macOS keeps refusing the file, start it from Terminal instead: open **Terminal**
(press `⌘ Space`, type *Terminal*, press Enter), type `bash ` (with a space after it), drag
`start-macos.command` from the folder into the Terminal window, and press Enter.

**Next time:** click the owl in the Dock, or find *Study Media Player* with Spotlight (`⌘ Space`)
or in Launchpad. If macOS asks whether Study Media Player may access a folder (Documents,
Downloads), click **Allow**: it needs to read your videos and its own folder.

**Open videos with it:** right-click a video in Finder → **Open With** → **Study Media Player**.
To open a whole course, drop its folder on the owl in the Dock. To use the player for every video
of a type: select a video → **File** → **Get Info** → *Open with* → Study Media Player →
**Change All…**. The app can be switched on and off in the player: **Settings** → *Applications
Folder, Dock & Open With*. If you move the player's folder, double-click `start-macos.command`
in its new place once; the app then follows it. To remove the player, untick that setting, then
delete the folder (your study library stays where it is).

### Linux

**Ubuntu 24.04 or newer, Debian 13, Linux Mint 22** and other systems that use `apt`:

1. Download the player: click the green **`<> Code`** button at the top of this page, then
   **Download ZIP**. In *Downloads*, right-click the ZIP file → **Extract Here**.
2. Open the extracted folder, right-click an empty spot in it → **Open in Terminal**, type
   `./start-linux.sh` and press Enter.
3. It lists the packages that are missing (VLC, the Qt toolkit for Python, ffmpeg, …) and asks
   *"Install them now?"*. Type `y` and press Enter for yes, then your password (nothing appears
   while you type it – that is normal). The player starts when the installation is done.
4. The player asks where to keep your study library. The recommended choice is right for almost
   everyone: click **Start**.

To get the player into the app menu and the dock, and into *Open With* for video files, run
once in the same folder: `tools/install_desktop_entry.sh`. After that, start it like any other
app (press the Super key and type *Study*).

If you prefer to type it all yourself:

```bash
sudo apt install vlc python3-vlc python3-pyqt6 qt6-wayland ffmpeg libxcb-cursor0
git clone <the address shown under the green Code button>
cd <the folder it created>
./start-linux.sh                      # or: ./start-linux.sh ~/Videos/MyCourse
tools/install_desktop_entry.sh        # optional: app menu, dock, "Open With"
```

**Fedora, Arch, openSUSE and others:** install VLC with your package manager (Fedora:
`sudo dnf install vlc`, Arch: `sudo pacman -S vlc`, openSUSE: `sudo zypper install vlc`), then
run `./start-linux.sh`: it puts the Python parts into a private `.venv` folder inside the
player's folder (after asking).

---

## 👣 First steps

1. **Add a course.** Click **📁 Import Folder** (on the right) and choose the folder that holds the
   lessons. The folder becomes a course named after it; its lessons are listed in name order
   (*Lesson 2* before *Lesson 10*). You can also drag the folder onto the player window.
   Every further folder becomes another course; switch between courses with the list at the top
   left.
2. **Watch.** Double-click a lesson. `Space` pauses, `J`/`L` jump back/forward 10 seconds,
   `F` is fullscreen, `Esc` leaves it. The speed button (`1×`) in the controls changes the speed.
3. **Write a note.** Press `N` (or click **📝 Notes (N)**) to open the notes panel. Type into the
   box and press `Ctrl+Enter`: the note is saved at the moment of the lesson where you started
   typing (click the time above the box to take the current moment instead). Click the time on a
   note later to jump back to that moment.
4. **Capture a slide.** Press `Alt+S` while the lesson shows the slide you want to keep. It is
   added to a note; **✏️ Draw & Annotate** lets you mark it up.
5. **Keep a notebook.** In the notes panel, open **📌 Notebook** for longer course notes. Or press
   `1`…`9` while watching to add a quick line to notebook 1…9 without leaving the video.
6. **Look at everything at once.** **📝 Notes Hub** (`W`) shows all notes, slides and notebooks of
   the course; **⊞ Grid** (`G`) shows every lesson with its progress.
7. **Export.** **🔮 Export ▾** in the notes panel makes a document for word processors, notes
   for note-taking apps, flash cards and more.

Press **`F1`** in the player for every keyboard shortcut, and see **⚙️ Settings** for options such
as what happens when a lesson ends, the jump step, and your backups.

> [!TIP]
> **Keep a second copy of your notes.** In **⚙️ Settings → Data Safety**, click **📂 Choose
> Folder...** under *Second copy* and pick a USB stick or a cloud-synced folder. The player then
> copies your notes, progress and slides there by itself, **every day or every week**, so they
> are safe even if your computer's disk fails.

---

## ❓ Questions and answers

**Can I use it as my everyday video and audio player?**
Yes. Open a file with it (*Open with*, or drag it onto the window): it plays at once, the other
files of that folder are listed after it, and it remembers where you stopped in each of them.

**Which files does it play?**
Video: MP4, MKV, AVI, WebM, MOV, FLV, WMV, M4V, TS / MTS / M2TS, MPG / MPEG, 3GP, OGV, VOB.
Audio: MP3, M4A, AAC, FLAC, WAV, OGG, Opus, WMA. It plays them with the VLC engine. It plays files
on your computer, an external drive or a network folder; it does not stream from websites.

**How do I write a note at an exact moment of a video?**
Press `N`, type the note and press `Ctrl+Enter`: it is saved at the moment where you started
typing. Click that time later to jump back. `Alt+S` adds the slide that is on screen.

**Can I speed up a lecture without the voice sounding strange?**
Yes, from 0.25× to 4×; the voice keeps its normal pitch. Click the `1×` button, or use `]` / `[`
while you watch.

**The subtitles come too early or too late. Can I fix that?**
Yes. Press `X` to show them later or `Z` to show them earlier (0.1 s per press, 1 s with
`Shift`), until they match the voice; the lesson keeps that timing. The **CC** button (or
**▶ Playback → 💬 Subtitles**) lists the subtitle tracks, adds a subtitle file from anywhere
(and removes it again), and fixes letters that come out wrong in older files (**Characters**).
**Reset All Subtitle Settings…** at its end puts everything back as it was at the start.

**Can I turn my notes into flash cards, or into notes for my note-taking app?**
Yes: **🔮 Export ▾** in the notes panel. Flash cards come as a tab-separated file that flashcard
programs can import: every note becomes a card with the lesson, the time and the slide on the
front and your note on the back. For note-taking apps that keep notes as Markdown files in a
folder, a lesson's notes become one Markdown file, each note under its time, with wiki links. The
same menu copies notes to paste into any note app, and makes plain Markdown, a course document
for word processors (`.odt`) and a web page.

**Does it need the internet or an account?**
No account, ever. Only the first start downloads the parts it needs (after asking); after that
it works without the internet, and nothing is sent anywhere.

**Is it really free?**
Yes. It is open-source software under the GNU GPL v3: no advertising, no paid version, no
account.

**Can I use it in another language?**
English and Turkish are built in: the player follows your computer's language, and **⚙️ Settings
→ 🌐 Language** switches it (it applies when the player starts again).

**Where are my notes, and can I take them to another computer?**
In your library folder ([Your data](#-your-data-where-it-is-kept-and-how-it-is-backed-up)).
Copy that folder to the other computer and choose it at the first start (or in **⚙️ Settings →
Library Folder**). If the lessons are in another place there, **⚙️ Manage → 📍 Relocate
Folder…** points the course to them.

---

## 🔒 Your data: where it is kept and how it is backed up

Everything the player keeps for you – courses, progress, notes, notebooks, slide pictures and the
automatic backups – is in **one folder, your *library folder***. Your **video files are not in
it**: they stay where they are, and the player only remembers where they are.

**The standard place (recommended).** Unless you choose otherwise, the library folder is the place
your system reserves for an application's own data. It belongs to your user account (other users
of the computer cannot open it on Linux and macOS), it is not mixed with your documents, and the
player finds it again automatically:

| System | Standard library folder |
| :--- | :--- |
| Windows | `C:\Users\<you>\AppData\Roaming\StudyMediaPlayer` |
| macOS | `/Users/<you>/Library/Application Support/StudyMediaPlayer` |
| Linux | `/home/<you>/.local/share/StudyMediaPlayer` |

These folders are hidden by the system. To see yours, use **⚙️ Settings → Library Folder → 📂 Open
Folder** (or **Help → About → Open library folder**).

**Choosing another folder.** At the first start the player asks where to keep the library: the
standard place, or **a folder you choose** – for example in *Documents*, or on a second disk with
more space. If the folder you pick already holds a library (for example one you copied from
another computer), the player opens it. You can change your mind at any time:
**⚙️ Settings → Library Folder → 🔀 Change Folder…** offers to

- **move your library** to the new folder – after a restart every file is copied and checked byte
  for byte, then the player uses the new folder. The old folder is kept as a spare copy (named
  *old library copy* and the date) until you delete it;
- **open a library** that is already in the folder you picked; or
- **start a new, empty library** there (your current one stays where it is, and you can switch
  back the same way).

Good to know about other places:
- **USB stick or external disk:** works, but the drive must be connected when the player starts.
  If it is not, the player asks you to connect it (it never quietly starts an empty library).
- **Folders that a cloud storage service keeps in sync:** better not for the library itself.
  The library is a database that is open while the player runs, and a sync service that changes
  its files meanwhile – or a second computer opening it at the same time – can damage it. For a copy in the cloud, use the *second copy* below with your cloud folder.
- **Network drives:** not recommended for the same reason (the database cannot lock its files
  reliably over a network).

Inside the library folder: `data/` (the database `study_player.db`, the slide pictures in
`snapshots/`, lesson thumbnails), `backups/` and a short start log, `app_launch.log`. When the
library is not in the standard folder, the standard folder only holds `library_location.json`,
which tells the player where the library is.

### Backups

- **Automatic:** every start makes a backup of the database. The newest 30 are kept, plus one per
  week for 8 weeks and one per month for a year.
- **Before anything risky** (restoring a backup, merging or deleting a course, removing a lesson,
  deleting a notebook, resetting progress, re-linking a course folder) a safety backup is made.
  These are kept for at least six months, and the 10 newest always.
- **Old backups go away by themselves**, so the backups folder does not keep growing. A backup
  holds only the database (notes, progress, settings), so it is small; slide pictures stay in the
  library folder. Backups made with **Backup Now** are kept until you
  delete them.
- **⚙️ Settings → Data Safety:** **Backup Now**, **Export (.zip)** (the database and every slide in
  one file), **Restore Backup…**, and **Open Folder**.
- **A second copy outside this computer:** in the same place, **Choose Folder…** under *Second copy
  on a USB stick or in a cloud-synced folder*. The player then copies the library there every day
  or every week. Keep it on a USB stick or in a cloud folder: a backup on the same disk does not
  help when the disk fails.
- **Moving to a new computer:** copy the whole library folder (for example onto a USB stick),
  install the player on the new computer, and at the first start choose **A folder I choose** and
  pick the copied folder (or, later, Settings → Library Folder → Change Folder…). Copy your videos
  too; if they end up in another place, re-link each course with **⚙️ Manage → 📍 Relocate
  Folder…** (progress and notes are kept).

---

## ⌨ Keyboard shortcuts

Press **`F1`** in the player for the full list. On a Mac, `Ctrl` is the **⌘ Command** key and
`Alt` is the **⌥ Option** key.

| Key | Action |
| :--- | :--- |
| `Space` / `K`, media and headset buttons | Play / pause |
| `J` / `L` | Back / forward by the jump step (10 s; Settings) |
| `←` / `→` | Back / forward 5 s |
| `↑` / `↓`, `M` | Volume, mute |
| `]` / `[` | Speed +0.1× / −0.1× |
| `>` / `<` | Speed +0.25× / −0.25× |
| `=` | Normal speed |
| `Shift+N` / `Shift+P` | Next / previous lesson |
| `V` | Next subtitle track (or off) |
| `Z` / `X` | Subtitles 0.1 s earlier / later (`Shift`: 1 s) |
| `Alt+S` | Capture the current slide into a note |
| `1` … `9` | Quick note into notebook 1 … 9 |
| `Ctrl+Enter` | Save the note you are typing |
| `W` / `G` / `P` / `N` | Notes Hub / course grid / lesson list / notes panel |
| `F`, `F11`, double-click | Fullscreen (`Esc` leaves) |
| `Ctrl+0` | Window back to a normal size, fully on the screen |

---

## 🔄 Update or remove the player

**Update to a new version:** download the new ZIP from this page and unpack it, then start it with
the `start-…` file as before (the first start sets up its parts again). Your library is not in the
program folder, so nothing of yours is lost; it opens as before. Then delete the old program
folder.

**Remove the player:** delete the program folder. Your library stays where it is – delete the
library folder too if you want to remove your study data (make a copy first if you might want it
again). On Linux, run `tools/install_desktop_entry.sh --uninstall` first. VLC and Python can be
uninstalled like any other program.

---

## 🩺 If something does not work

| Problem | What to do |
| :--- | :--- |
| *"Python 3.10 or newer is needed"* | Install Python from [python.org/downloads](https://www.python.org/downloads/) (Windows: tick *Add python.exe to PATH* in the installer), then start the `start-…` file again. |
| *"VLC Not Found"* | Install VLC from [videolan.org](https://www.videolan.org/vlc/). Windows: the normal 64-bit VLC. Mac: VLC must be in the *Applications* folder, the Apple Silicon or Universal version on Macs with an Apple chip. |
| Windows / macOS will not open the `start-…` file | See step 2 for your system above ("Run anyway" / "Open Anyway", or the Terminal way on a Mac). |
| Downloading the parts fails | Check the internet connection and start the file again. On Windows, a very long folder path can also be the cause: move the player's folder to e.g. `C:\StudyMediaPlayer`. |
| Windows: the Start menu or desktop shortcut does nothing | Double-click `start-windows.bat` in the player's folder: it repairs the set-up (for example after Python was updated) and the shortcuts work again. |
| Mac: the app in the Dock or Launchpad does nothing | Double-click `start-macos.command` in the player's folder: it repairs the set-up (for example after Python was updated or the folder was moved) and the app works again. |
| Lessons show plain coloured pictures instead of thumbnails | ffmpeg is missing (Linux: `sudo apt install ffmpeg`; the Windows and Mac set-up includes it). |
| *"Your library folder is not available"* | Connect the USB stick or disk it is on and click *Try Again*, or choose where the library is now. |
| *"Lesson File Not Found"* | The video was moved or renamed. **⚙️ Manage → 📍 Relocate Folder…** links the course to the folder's new place. |
| Blurry on Linux with display scaling | `sudo apt install qt6-wayland` |

**Check what is installed:** run the start file with `--check` (Windows: open a terminal in the
folder and type `start-windows.bat --check`; Mac and Linux: `./start-macos.command --check` or
`./start-linux.sh --check`). It lists Python, the window toolkit, VLC, ffmpeg and where the library
folder is. When you report a problem, please include that list, and if the player closed
unexpectedly, the end of `app_launch.log` in your library folder (on a Mac also
`.venv/last-start.log` in the player's folder).

---

## 🧪 For developers

```bash
sudo apt install python3-pytest xvfb   # once (Ubuntu); elsewhere: pip install -r requirements-dev.txt
tools/run_tests.sh                     # the whole suite: database, backups, library folder, merge/export,
                                       # widgets, real LibVLC playback (frame mode + X11 window mode)
python3 main.py --check                # what the player finds on this computer
python3 tools/make_screenshots.py      # regenerates docs/screenshots from the sample course
python3 tools/make_screenshots.py --tr # the same in Turkish: docs/screenshots/tr (README.tr.md)
python3 tools/translations.py          # texts without a Turkish version, wrong placeholders
```

Tests run in a throw-away library folder on a private D-Bus bus, so they never touch a real
library or the desktop session. Many of them were written against copies of a real library
(private, not part of this repository). Where those copies are missing - on your computer, and
on GitHub - `tests/stand_in_library.py` generates stand-ins with the same structure (an old
database with Windows paths, slides, backups, lecture videos made with ffmpeg; all invented),
so every test runs everywhere. `tests/sample_library.py` adds a course made through the player's
own code, which also provides the screenshots of this page.

How the code is organised, and the rules that keep it correct (threading with LibVLC, the two
video output modes, the library folder, safe database changes, …):
**[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)**. Want to help? **[CONTRIBUTING.md](CONTRIBUTING.md)**.

**What is in this folder**

| Path | What it is |
| :--- | :--- |
| `start-windows.bat`, `start-macos.command`, `start-linux.sh` | The start files for each system (check what is needed, set it up, start the player) |
| `main.py` | The program's starting point |
| `config.py`, `library_location.py`, `database.py`, `vlc_player.py`, … | The program itself; `ui/` holds the windows and panels |
| `i18n.py`, `translations/` | The player's texts in other languages: `tr.json` holds the Turkish ones |
| `assets/` | The icon (the owl, also in small sizes) and small pictures used by the interface |
| `tools/` | Helpers: the test runner, the Linux app-menu entry, a verified safety copy of a library (`safeguard_library.py`), importing a library from a Windows installation with changed folder paths (`migrate_windows_data.py`), the README screenshots |
| `tests/` | The automated tests |
| `docs/` | The architecture notes and the screenshots of this page (`docs/screenshots/tr/`: of the Turkish page) |
| `requirements.txt`, `requirements-dev.txt` | The Python packages the player (and its tests) need |
| `.github/` | The automated test runs on GitHub (Linux, Windows, macOS), and the forms for reporting a problem or an idea |
| `LICENSE` | The license (GPL v3) |
| `SECURITY.md` | How to report a security problem privately |
| `CONTRIBUTING.md` | How to report a problem, suggest an idea or change the code |

**Supported formats** – video: `.mp4 .mkv .avi .webm .mov .flv .wmv .m4v .ts .mts .m2ts .mpg .mpeg .3gp .ogv .vob`;
audio: `.mp3 .m4a .aac .flac .wav .ogg .opus .wma`.

---

## 🤖 How this was made

This project was designed, directed and tested in daily use by its author; most of its code
was written with AI coding assistance. Every change is checked by the automated test suite
above, which also plays real video through LibVLC, and the player makes verified backups of your
library at every start. Software can still contain mistakes: keep the automatic backups (and a second copy), and please
report problems in the *Issues* tab.

---

## 📜 License

Copyright © 2026 the Study Media Player authors.

Study Media Player is free software: you can use, study, share and change it under the terms
of the **GNU General Public License v3.0 or later** ([LICENSE](LICENSE)). It is distributed in
the hope that it will be useful, but **without any warranty**, without even the implied
warranty of merchantability or fitness for a particular purpose (sections 15 and 16 of the
license).

It is built on Qt 6 (LGPL v3) through PyQt6 (GPL v3), LibVLC and python-vlc (LGPL v2.1 or
later, from the VideoLAN project), FFmpeg (run as a separate program for thumbnails; on Windows
and macOS the copy that comes with the imageio-ffmpeg package) and SQLite. VLC
is a trademark of VideoLAN; this project is not affiliated with or endorsed by VideoLAN.
