# Jorah YouTube reader: privacy policy

Last updated: 2026-11-30.

"Jorah" is a personal assistant that one person runs for their own YouTube channel. Its Google
sign-in is not offered to anyone else. This page says what it does with Google data.

## What it reads

Only with the channel owner's sign-in, and only these two read-only permissions:

- `youtube.readonly`: the channel's title, handle and public counts, and its uploads' titles,
  dates, privacy settings and public counts.
- `yt-analytics.readonly`: the channel's own analytics, such as views, watch time, retention,
  subscribers gained and traffic sources.

It cannot upload, edit, delete, comment or change any setting. The program refuses a sign-in that
carries any other permission.

## Where the data goes

- The sign-in token and the analytics it reads are stored on the owner's own computer, in files
  only the owner's assistant account can read. The analytics are kept in one local database so
  that the owner can compare a video's results over time.
- When the owner asks the assistant about the channel, the numbers needed for that answer become
  part of that conversation, which is processed by the language-model provider the assistant uses.
- The data is not sold, not shared with anyone else, not used for advertising, and not used to
  train any model by this app.

Use of information received from Google APIs follows the
[Google API Services User Data Policy](https://developers.google.com/terms/api-services-user-data-policy),
including the Limited Use requirements.

## Removing it

- Revoke access at any time at myaccount.google.com, Security, Third-party apps and services.
- Deleting the token file and the local database removes everything the app stored.

## Contact

Open an issue in [this repository](https://github.com/AdamHikl/jorah/issues).
