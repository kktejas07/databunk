# Google's review: answers to paste

What Google asks for before anyone outside the 100-person test list can connect a Drive. Source: [Restricted scope verification](https://developers.google.com/identity/protocols/oauth2/production-readiness/restricted-scope-verification), read in December 2026; check it again before you submit. Google decides; nothing here guarantees approval.

## Before you submit
- [ ] The public site shows what Databunk does and links to `/privacy` and `/terms` (GO_LIVE.md, section 3b). Both must be on the same domain as the homepage.
- [ ] You own that domain in [Google Search Console](https://search.google.com/search-console), signed in with an account that is Owner or Editor of the Google project.
- [ ] The consent screen has the app name **Databunk**, the logo, the homepage, the privacy policy and the terms addresses.
- [ ] Brand verification is done first (Google says 2 to 3 working days) and published.
- [ ] Under **Data access**, exactly these scopes are listed: `openid`, `email` (sign-in), `drive.readonly`, `drive`. The server asks for no others.
- [ ] A real move between two Google accounts has worked (GO_LIVE.md, section 5). The video needs it.
- [ ] A lawyer has read the privacy policy and the terms.

## Why each permission is needed
**`https://www.googleapis.com/auth/drive.readonly`**

> Databunk moves a person's files from one Google Drive account to another. For the account being moved from, it needs to list all files and folders, to show the person duplicates, unused files and the total size before anything moves, and then to read the files the person approved. Files for which Drive has no checksum, and Google documents the person asked to have converted, are read once while the plan is made, to compute a checksum. This account is never changed.
>
> `drive.file` is not enough: it covers only files created by the app or picked one by one. A person moving a whole Drive has thousands of files in nested folders that were created elsewhere, and cannot pick each one. `drive.metadata.readonly` is not enough: it lists files but cannot read their contents, so nothing could be copied.

**`https://www.googleapis.com/auth/drive`**

> For the account being moved to, Databunk creates folders and uploads the approved files, and checks the size and checksum of each result. Before each upload it looks for the same file (same folder, name, size and checksum) in the destination, and for the folder, so that a move into a Drive that already holds some of the files does not create second copies.
>
> `drive.file` is not enough: it cannot see the files and folders that already exist in the destination, so the app could not avoid duplicates or place files in existing folders. For the account being moved from, the app offers read-only access and says that it is enough.

If Google answers that `drive.file` is enough for the destination: that is a change we can make, at the cost of not noticing files that are already there. It would leave `drive.readonly` as the only restricted permission.

## How the data is handled (for the security questions)
- File contents pass through the server in parts, in memory, and are not stored. Exception: a WebDAV destination needs the whole file, which is put in a temporary file and removed after sending. Google-to-Google moves do not use it.
- Stored: file names, folders, sizes, dates, checksums and results; the Google account's email; the refresh token, encrypted with a key kept outside the database. Access tokens are kept only in memory.
- Disconnecting deletes the token and revokes it at Google. Deleting a workspace removes everything (`python -m app.beta forget`).
- Every connection, plan approval and move is written to a tamper-evident activity record.
- The optional assistant sends file names to Anthropic. **Leave `ANTHROPIC_API_KEY` empty until the review is over**: Google's rules on passing Drive data to an AI provider would otherwise become part of the review.
- Because contents pass through our server, Google also asks for a security assessment by an approved assessor, again every 12 months. Ask two assessors for a price early.

## The video (YouTube, Unlisted, English, 3 to 4 minutes)
Use two test accounts that hold only made-up files. Keep the address bar visible all the time.

| | Show | Say |
|---|---|---|
| 1 | The public homepage, then the privacy policy | "Databunk moves files from one Google Drive to another." |
| 2 | Sign in to the app with **Continue with Google** | "Signing in only confirms who I am." |
| 3 | Connect the old account, **read only**. Stop on Google's page: app name, and the client ID in the address bar (`client_id=…`) | "For the account I am leaving, Databunk asks to see and download files. It cannot change them." |
| 4 | Run the health check: file list, duplicates, unused files | "It needs the whole list to find these." |
| 5 | Connect the new account, **full access**. Stop on Google's page again | "For the new account it needs to create folders and files, and see what is already there." |
| 6 | Build the plan, approve it, watch the copy | "Nothing is copied before I approve." |
| 7 | The report, then the files in the new Drive | "The size and checksum of each copy were checked." |
| 8 | Disconnect both accounts, then Google's connected-apps page without Databunk | "Disconnecting ends the access at Google too." |
