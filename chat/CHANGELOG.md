# Change log of Dewdrop

Newest first. This file starts on 2026-12-25; for earlier changes see `git log -- chat` and [docs/STATUS.md](../docs/STATUS.md).

## 2026-12-29
- **The browser may open any address, if you want that.** A new switch in the browser, under "Settings, allowed sites and logins": "Let Dewdrop open any address, but ask me first".
  Dewdrop then shows you the whole address and opens it only after your yes. Off at first, and set apart for General and Uncensored.

## 2026-12-28
- **Pictures from the web.** "Show me some red cars" puts up to six pictures in the chat, each with a link to its website. Dewdrop fetches and keeps them itself, so the websites
  don't see you. The model sees them too: ask which one is the oldest, or (with Images) have one changed. General and Uncensored.
  - Fixed the same day: many large pictures at once could take all of Dewdrop's memory and restart it. They are now unpacked one at a time.
- **The browser is new to look at.** It opens by itself when Dewdrop uses it: beside the chat, or as a card on a phone. You see its cursor go to what it clicks, and what it is doing.
  - **Searching works.** Google and others refuse a browser that a program controls, so searches go through our own search engine, also when you type words in the address bar.
  - **Sharp.** The page is shown as sharp as your screen as soon as it stands still, and a slow line gets smaller pictures while it moves.
  - **The model has eyes.** It gets a picture of the page next to the text, so it sees photos, maps and charts. What you typed in a field is dots in it.
  - **Fewer questions.** A page from a search opens without asking, unless you were on that site yourself in this browser: then there can be a login. Typing something there is still asked.
  - Click in the page to use it yourself. When Dewdrop needs it, it asks it back.
- **Chats can make pictures.** Ask for one in General or Uncensored: the model writes the text for the image model, the PC changes models, and the picture appears in
  the answer with the same progress bar as in Images. The model can see it, so "does it fit?" and "try again" work.
  - It can change a picture too: "give me a red hat" with a photo, or a picture it just made.
  - The picture is in Images too. It stays there when you delete the chat; delete it in Images and it is gone from the chat.
  - Stricter rules than in Images, because the model writes the text: nothing sexual when somebody under 18 comes up in the chat, or when you sent a photo in it.
  - Only for who may use Images, with the passkey lock on. No videos from a chat yet.
## 2026-12-27
- **Clear Source: the improvements of 21 November are in at last.** Pull requests #56, #57 and #58 were merged into each other instead of into `main`, so they never went live.
  - Quotes that are almost right become the source's exact words; quotes that are in no source are taken out, and a note says how many.
  - It reads the documents on your sources page, and your notes help it choose where to search. "Summarise this file" uses only the file.
  - Sources that disagree are named in a "⚠ Bronnen verschillen" box. NHG-Standaarden is a new default source; everyone gets it once.
  - Sources under an answer are grouped by what they are, in the language of the answer. While it writes, the time keeps counting.
  - Adding a website also asks its name, group and note.
- **Clear Source reads PDFs**, up to 200 pages, and picks the parts that fit your question. It used to see only the search engine's short summary of them.
  - It reads the whole abstract of a study. Until now it saw only the first 1200 characters, so often not the conclusion.
  - Quotes are whole sentences: one that stops halfway is completed from the source.
  - A journal, news item or meeting minutes on a guideline maker's website is called a publication, no longer a guideline.
  - The "sources differ" warning always gets its own box, in the language of the answer.
- **A chat you open while the page loads stays open.** The page could jump to your latest chat, and a message could land there.
- Escape stops an answer. Retry only on the last answer. "Copied ✓", "Compressed ✓". The word next to the stop button is gone; the drop shows the phase.
- **Fixed: passkeys in Firefox on a Mac.** Adding a passkey and unlocking your chats opened Firefox's own security key window. They now ask for Touch ID in the Mac's
  own window, as signing in already did. In Firefox on a Mac a new passkey is always one of the Mac itself; add a USB security key in another browser.

## 2026-12-26
- **Claude sessions can have pictures made in bulk** (`imagegen/API.md`), through a small service of its own with its own key. That key opens no account, chat or stored picture. The same fixed
  rules, only the models without licence conditions, and chats always go first. Nothing is stored on the server.
- **Dewdrop can look at pictures** in General and Uncensored: the paperclip, paste or drag. Ask what is on a photo, or let it read a receipt or a screenshot. One picture takes about 6 seconds;
  it sees the newest 6 of a chat. A photo gets smaller on your device first, without the place and the camera, and is kept encrypted like the rest of the chat. Clear Source stays text only.
- **Deleting a chat now also deletes its files.** They stayed behind, encrypted but unreachable. A photo you take off a message before sending is deleted too.
- **Fixed: a message could leave before its file was there.** Sending waits for the upload.
- The time left in Images no longer goes wrong when the model is loaded during the first step.
- **A smooth progress bar in Images.** The bar and its numbers move all the time and show the time left, from the steps the PC really did. Under it are the PC's own live numbers: how busy the
  graphics card is, its memory, power and temperature, and the speed of the disk while a model loads.
- **Fixed: a video could stand still for minutes** (10 minutes for 3 seconds of video, now 2). The PC ran into a limit of Windows on memory for the graphics card.
- **Videos** in Images: choose Wan 2.2 under "Videos" in the model menu, a shape and 3 or 5 seconds. 5 seconds take about 3 minutes; you can close the page. No sound yet. The rules, the
  encryption and the storage are those of images.
- **Fewer traces.** When an answer fails, the log says only what kind of error it was, never a piece of the text. A crash can no longer write open chats to a disk.
- **The text of an image is no longer in the backups.** Texts, settings and keys of images moved to the volume of the images, which has no backup. Delete an image and its text is gone
  too. What you made before moves the first time you open Images.
- **Fixed: "Maximum call stack size exceeded" when editing a photo.** Turning a large photo into text before encrypting it went wrong in one go; it goes in small pieces now. The tests
  use a photo of 12 megapixels from now on, no longer a small one.
- **Edit a photo** in Images: the button with the picture and the plus, or "Edit this" on a picture you made. Say what should change ("give me a red hat"); the rest stays as it was.
  The photo itself is not kept, only the result. Place and camera data in the file never leave your device. Fixed rule: no sexual or undressing edits of photos.
- **Choose the image model**, next to the style: Z-Image Turbo (as before), FLUX.2 Klein (the fastest), FLUX 3 Klein and Krea 2 Turbo (the highest rated), or the full Z-Image
  (the most like a painting).
- **Cloudflare can no longer read along** (SPEC §24, `ENCRYPTION.md` "On the way"). Everything between your screen and Dewdrop is encrypted once more inside HTTPS: messages, answers,
  titles, files, pictures, passwords. Dewdrop refuses anything that is not. What it still sees: that you use Dewdrop, when, how much, your username and the cookies.
- **Encrypted inside the homelab too**: Dewdrop talks to the model's gateway, the search engines and the browsers over TLS and accepts only the homelab's own certificates (`HOME_CA`).
- **Images sits below New chat** and opens inside the app. From Make on you see every step: sent, image model, drawing (step 3 of 8), saved, with the seconds. Your text stays in the
  box, and you can chat while it draws.
- **Fixed: Make did nothing, and only emptied the text.** The browser ran the new page with an older script from Cloudflare's cache. Every release now has its own address for scripts and
  styles (SPEC §23), so this can't happen to any page any more.
- **Images** (SPEC §22): make pictures on the PC, with styles after the old Dutch masters. They open only with your passkey and the server's key together, and are
  not backed up. One fixed rule: no sexual images of children. Needs the right `images`, and for now works only for the owner. See [`imagegen/`](../imagegen/README.md).
- The loading bar of Uncensored moves smoothly, with one decimal, at the speed of the real load. Uncensored now stays loaded for an hour without use.
- Chats keep more: pages, search results and thoughts of an answer no longer count as length of the chat, so it is compressed much later; then
  60 % of it stays word for word (was: 4 messages), and the summary of the rest is more complete.
- The browser no longer opens by itself: its button lights up and says "Watch", and the chat says what is being done. Dewdrop uses it without
  being told to. The picture is smoother and reading a page takes less long. It can look for something on a
  long page instead of reading all of it. It explains why logging in with Google is refused.

## 2026-12-25
- **A browser that Dewdrop can use** (SPEC §21): it opens sites, searches and clicks while you watch, and you take over to log in. New sites and
  everything that could change something are asked first. For General and Uncensored, apart from each other. Needs the right `browser`. The
  service is in [`browser/`](../browser/README.md).
- **A web page can no longer trick the model into sending your chat away.** It opens only links you typed, search results and the
  profile's own sites (`coder/openable.py`, SPEC §12.3).
- Opens more: PDFs, news feeds, CSV and JSON, and PubMed articles. When a page can't be read, the answer knows why.
- **Lock your chats with your passkey** (Settings, off until you switch it on): your stored chats then open only with your passkey
  and the server's key together. With a recovery code. Locks itself after 15 minutes without use. (`ENCRYPTION.md`)
- Uncensored searches the web and opens pages through the VPN, or not at all (`coder/webroute.py`, SPEC §12.3). General and
  Clear Source go the normal way.
- The web and PubMed functions moved from `coder/tools.py` to the shared [`tools/webtools/`](../tools/README.md). Nothing changes
  for users. `coder/tools.py` keeps what is Dewdrop's own: which tools a profile offers and what the page shows about them.
- A change of the root `Makefile` no longer releases a new version. A change of `tools/webtools/` does.
