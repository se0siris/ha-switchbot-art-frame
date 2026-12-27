# SwitchBot Art Frame Tools

> [!IMPORTANT]
> This is not an official SwitchBot integration and isn't affiliated with or
> supported by SwitchBot. It relies on reverse-engineered Bluetooth commands
> and SwitchBot's undocumented app API, so a firmware update for the frame or
> a change to SwitchBot's servers could stop some or all of it working.

A Home Assistant custom integration that adds image management to a
first-generation SwitchBot AI Art Frame already set up in the core SwitchBot
Bluetooth integration, so
the images stored on the frame can be managed from Home Assistant rather than
the SwitchBot app. It adds a sensor listing the stored images, actions to
delete an image and to put a new image on the frame, and a dashboard card for
sending an image from the browser. It doesn't connect to the frame or hold its
encryption key itself: every Bluetooth command goes through the device the
core integration already manages.

## Supported frames

The first-generation SwitchBot AI Art Frame, which comes in three sizes:

| Size  | Resolution | Status                                                |
|-------|:----------:|-------------------------------------------------------|
| 13.3" | 1200×1600  | Tested                                                |
| 7.3"  |  800×480   | Tested                                                |
| 31.5" | 2560×1440  | Untested; the actions should work, but see below      |

`show_image` (with its `fit` field) and the dashboard card resize images for
any of the three, using the [size and orientation](#size-and-orientation) set
for the frame.

The **AI Art Frame 2** (released October 2026) is not supported and probably
won't work. It may not be recognised by the core SwitchBot integration yet,
and it may work very differently: different commands, screen resolutions and
image storage. Reports from owners are welcome in the
[issues](https://github.com/se0siris/ha-switchbot-art-frame/issues).

## Requirements

- **Home Assistant 2026.10.1** (PySwitchbot 2.9.0). This is the version it is
  built and tested against; it uses internals of other integrations that may
  change in later releases (see [Caveats](#caveats)).
- **SwitchBot Bluetooth** (the core `switchbot` integration), with the Art
  Frame already set up in it. This is required for everything: this
  integration reuses that entry's device, encryption key and Bluetooth routing.
- **Bluetooth in range of the frame.** Home Assistant talks to the frame
  itself only over Bluetooth (uploads and the cloud album go over the
  internet), so the frame must be in range of a Bluetooth adapter on the Home
  Assistant machine or of a Bluetooth proxy. If the frame is too far from Home
  Assistant, an [ESPHome Bluetooth proxy](https://esphome.io/projects/?type=bluetooth)
  placed near it extends the range; Home Assistant routes commands through
  whichever adapter or proxy can reach the frame. The proxy must allow active
  connections (`active` under `bluetooth_proxy`). That is the default on ESP32
  and RP2040 boards; BK72xx and LN882x boards only relay advertisements, so
  they can't be used to send commands to the frame.
- **SwitchBot Cloud** (the core `switchbot_cloud` integration), set up with
  your SwitchBot API token and secret. Needed for `show_image`, `upload_image` and
  sending images from the dashboard card, because new images are uploaded
  through it.
- **A SwitchBot account** with an email and password (accounts that sign in
  with Google or Apple won't work), added to this integration. Needed for
  `show_image` and the dashboard card, including its picture of the current
  image, and to remove deleted images from SwitchBot's cloud album. See
  [SwitchBot account](#switchbot-account-optional).

| Feature                     | SwitchBot Bluetooth | SwitchBot Cloud | Account  |
|-----------------------------|:-------------------:|:---------------:|:--------:|
| Local images sensor         |         yes         |                 |          |
| `delete_image`              |         yes         |                 | optional |
| `download_image`            |         yes         |                 |          |
| `upload_image`              |         yes         |       yes       |          |
| `show_image`                |         yes         |       yes       |   yes    |
| Card: send an image         |         yes         |       yes       |   yes    |
| Card: show current image    |         yes         |                 |   yes    |

## Install

[![Open your Home Assistant instance and open this repository in HACS.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=se0siris&repository=ha-switchbot-art-frame&category=integration)

With [HACS](https://hacs.xyz):

1. In HACS, open the ⋮ menu → **Custom repositories**, add
   `https://github.com/se0siris/ha-switchbot-art-frame` with the type
   **Integration**. (The button above does this for you.)
2. Find **SwitchBot Art Frame Tools** in HACS and download it.
3. Restart Home Assistant.

Or by hand: copy `custom_components/switchbot_art_frame` into your Home
Assistant config's `custom_components` folder, then restart Home Assistant.

Then go to Settings → Devices & services → Add integration → **SwitchBot Art
Frame Tools**, pick the frame, and set its size and orientation.

The integration adds one entity to the existing Art Frame device.

### Local images sensor

The sensor's state is the number of images stored on the frame (at most 10).
Its attributes are:

- `image_ids`: the stored images' IDs, oldest first;
- `current_image_id`: the image on display;
- `free_slots`: how many more images the frame can hold;
- `frame_size`, `orientation`: the frame's
  [size and orientation](#size-and-orientation), as set in the integration.

Some frames list one entry more than they hold: a `0`, or the newest image a
second time. The sensor leaves those out of `image_ids` and its count. Such a
frame still counts as full at 10 entries, so with 9 images `free_slots` is 0
and `show_image` makes room first. The SwitchBot app may show a free place.

The sensor updates when the frame advertises over Bluetooth and after each
action. `homeassistant.update_entity` on the sensor reads the frame's status
straight away.

### Size and orientation

The frame doesn't tell Home Assistant its size or which way round it is
mounted, so these are set when adding the integration: the screen size in
inches (13.3" unless changed) and portrait (the default) or landscape. To
change them later, for example after turning the frame, select **Configure** on
the integration's entry.

The dashboard card uses them, and so does `show_image` when `fit` is set.

### SwitchBot account (optional)

Add your SwitchBot account's email and password while setting up, or later
with **Reconfigure** on the integration's entry. Reconfigure also changes or
removes the account.

The password is used only to log in and isn't stored. Logging in returns
session tokens, which are stored in Home Assistant's config like other
integrations' tokens and renewed automatically (SwitchBot's access tokens last
two hours, the refresh token 30 days). If SwitchBot ends the session, Home
Assistant shows a **Re-authenticate** prompt under Settings → Devices &
services asking for the password again. Until then `show_image` and sending
from the card fail, `delete_image` deletes only from the frame, and the card
shows the current image only if its picture is already saved. Updating from
version 0.5 or earlier swaps a stored password for tokens the first time the
integration starts and can reach SwitchBot. If SwitchBot refuses the password,
it is removed and Home Assistant asks for it again.

The account is used with SwitchBot's private app API (the one PySwitchbot uses
to fetch encryption keys), found by reading the SwitchBot app's Art Frame
module. SwitchBot doesn't support third-party use of it, it could change
without notice, and using it may be against SwitchBot's terms.

## Actions

Every action targets the frame's Local images sensor. Each returns a response
when called with `response_variable` in a script or automation, or with
**Return response** in Developer tools → Actions.

If the frame is unavailable in Home Assistant (no recent Bluetooth
advertisements), Home Assistant skips the action without an error. A response
that doesn't include the sensor's entity ID means the action didn't run.

### show_image

Puts a new image on the frame and shows it. Needs the SwitchBot Cloud
integration and a SwitchBot account.

Fields (give exactly one of the first four):

- `image_url`: a web address. Without `fit`, SwitchBot's servers must be able
  to reach it; with `fit`, Home Assistant fetches it, so addresses on your own
  network work too (but not `localhost`);
- `image_path`: an image on the Home Assistant machine, in a folder Home
  Assistant is allowed to read (such as `/config/www` or `/media`; see
  `allowlist_external_dirs`);
- `image_data`: an image, base64-encoded or as a `data:` URI. Avoid it
  in automations and scripts: their traces keep the action's data, image
  included. Use `image_path` or `media` there;
- `media`: an item from Home Assistant's media browser: an image in a media
  folder or uploaded to Home Assistant, or a camera or image entity, whose
  current picture is used. Sources that give a full web address also work;
  others (such as Synology Photos) don't;
- `fit`: resize the image to the frame's resolution. `fill` crops it to fill
  the frame, and `fit` shows the whole image with borders. Without it,
  the image is sent as it is. See [Resizing](#resizing);
- `size`: with `fit`, the screen size to resize for, in inches: `13.3`, `7.3`
  or `31.5`. Defaults to the
  [size set for the frame](#size-and-orientation);
- `orientation`: with `fit`, the orientation to resize for: `portrait` or
  `landscape`. Defaults to the one set for the frame;
- `background`: with `fit`, what fills the borders and any transparent areas:
  `white` (default), `black`, `blur` (the image itself, enlarged and blurred;
  transparent areas stay white) or a colour such as `"#0a1a2f"` (in YAML, the
  quotes are needed). The frame has six ink colours, so most other colours
  look speckled up close;
- `make_room` (default `true`): if the frame is full, delete its oldest image
  first, and if SwitchBot's cloud album is full of uploads the frame never
  downloaded, remove the oldest of them. With `false`, the action fails
  instead.
- `show` (default `true`): display the image once it has downloaded. With
  `false` it is only stored on the frame, for example to fill the frame for
  its own slideshow without flipping through every new image.

Everything except an `image_url` without `fit` is sent to SwitchBot inline, so
no public URL is needed. SwitchBot rejects uploads larger than about 1 MiB, so
without `fit` the image must be a PNG or JPEG under about 650 KB (900,000
base64 characters). An image that can't be used is rejected before anything on
the frame changes.

#### Resizing

With `fit` set, Home Assistant prepares the image the way the dashboard card
does: it turns photos upright, resizes to the frame's resolution, fills borders
and transparent areas with the `background`, and sends a PNG if that is small enough or a JPEG
otherwise. It reads PNG, JPEG, WebP, AVIF, GIF (the first frame) and BMP, up
to 30 MB and 64 megapixels.

Without `fit`, an image of a different shape is scaled to fit the
screen, with a blurred copy of it filling the gaps.

For `image_url`, anyone who may use the action can have Home Assistant fetch
an address on your network this way. It only ever sends on something that is an
image, and the error doesn't say why a fetch failed; to see the reason, turn on
debug logging for the integration.

The action:

1. removes entries from the frame's cloud album for images no longer on the
   frame (left over from deletes made outside the SwitchBot app), so they
   don't count against the cloud's 10-image limit;
2. if `make_room` is `true`, makes room: if uploads the frame never
   downloaded (left by an earlier `show_image` whose download failed, or by
   `upload_image`) would fill the cloud's 10 slots, removes the oldest of
   them, and if the frame is full, deletes its oldest image, on the frame and
   in the cloud;
3. uploads the image through the SwitchBot Cloud integration (the same call
   `switchbot_cloud.upload_art_frame_image` makes);
4. finds the ID SwitchBot assigned to the new image in the cloud album;
5. tells the frame over Bluetooth to download that image, which it fetches
   over its own Wi-Fi (about 25 seconds), and shows it (unless `show` is
   `false`). A download that never starts is retried once, as for
   `download_image`.

Response:

- `image_id`: the new image's ID;
- `image_ids`, `current_image_id`: the frame's images and the one on display
  afterwards;
- `progress`: the download percentages the frame reported;
- `deleted_image_id`: the image deleted to make room, or `null`;
- `removed_cloud_leftovers`: the IDs of the cloud album entries removed in
  step 1;
- `removed_pending_uploads`: the IDs of the never-downloaded uploads removed
  in step 2.

```yaml
action: switchbot_art_frame.show_image
target:
  entity_id: sensor.art_frame_eeff_local_images
data:
  image_path: /config/www/frame/today.png
```

A camera's current picture, resized to fill the frame:

```yaml
action: switchbot_art_frame.show_image
target:
  entity_id: sensor.art_frame_eeff_local_images
data:
  media:
    media_content_id: media-source://camera/camera.garden
    media_content_type: image/jpeg
  fit: fill
```

> [!TIP]
> Without `fit`, SwitchBot's servers fetch `image_url`, and they fail on some
> addresses, such as ones that redirect (Wikimedia Commons' `Special:FilePath`
> links, for example) or very large images. Setting `fit` avoids this, as Home
> Assistant fetches and resizes the image itself.

### delete_image

Deletes one image stored on the frame, over Bluetooth. With a SwitchBot
account, it also removes the image from the frame's cloud album, as the
SwitchBot app does. `show_image` makes room by itself, so this is mainly for
removing a particular image.

Fields:

- `image` (required): one of
  - an image ID from the sensor's `image_ids` attribute (for example `16`);
  - `current`: the image on display;
  - `oldest` or `newest`. The frame lists its images oldest first, so `first`
    and `last` mean the same. (The SwitchBot app lists them the other way
    round.)

If the image is the one on display and the frame holds others, the frame is
switched to the next image first, so it is never left showing a deleted
image. The action reads the frame's status before and after, and fails if the
image is still listed afterwards. The cloud album delete is best effort: if it
fails, the image is still deleted from the frame.

Response:

- `deleted_image_id`: the image deleted;
- `switched_to_image_id`: the image switched to first, or `null`;
- `remaining_image_ids`: the images left on the frame;
- `cloud_deleted`: `true` or `false`, or `null` without an account;
- `cloud_error`: why the cloud delete failed, when it did.

```yaml
action: switchbot_art_frame.delete_image
target:
  entity_id: sensor.art_frame_eeff_local_images
data:
  image: oldest
response_variable: deleted
```

### download_image

Tells the frame to fetch an image that is already in SwitchBot's cloud for it,
as tapping **Sync** in the SwitchBot app does. The frame downloads it over its
own Wi-Fi. `show_image` covers the whole process including this step, so this
action is only needed for an image uploaded some other way.

Fields:

- `image_id` (required): the ID SwitchBot's cloud assigned to the image, 1 to
  255. The frame requests that ID from the cloud, so any other ID fails
  (download state 3).
- `show` (default `true`): show the image once it has downloaded.

The frame must have a free slot, and the ID must not already be on it.

While the frame downloads it sometimes doesn't answer the progress check, or
the Bluetooth connection drops for a moment; the action waits these out. If
the download never starts (the frame refuses the command, or reports it failed
or idle before downloading), it is started again once, after a few seconds.
Once the frame has started downloading, the download is never started a second
time. Before reporting a failure, or a download still running after 2 minutes,
the action checks whether the image is on the frame after all.

Response: `image_id`, `image_ids`, `current_image_id` and `progress`, as for
`show_image`.

```yaml
action: switchbot_art_frame.download_image
target:
  entity_id: sensor.art_frame_eeff_local_images
data:
  image_id: 16
```

### upload_image (experimental)

Uploads the image at a web address to SwitchBot's cloud for the frame, through
the SwitchBot Cloud integration, and returns SwitchBot's reply. It makes the
same call as `switchbot_cloud.upload_art_frame_image`, which discards the
reply. The frame doesn't fetch the image until told to with `download_image`.

Fields:

- `image_url` (required): a web address SwitchBot's servers can reach.

Response:

- `cloud_response`: SwitchBot's reply to the upload.

```yaml
action: switchbot_art_frame.upload_image
target:
  entity_id: sensor.art_frame_eeff_local_images
data:
  image_url: https://example.com/frame/today.jpg
response_variable: upload
```

## Dashboard card

<p>
  <img src="https://raw.githubusercontent.com/se0siris/ha-switchbot-art-frame/main/docs/card.webp" alt="The card showing the image on display, in a picture frame" width="400" align="top">
  <img src="https://raw.githubusercontent.com/se0siris/ha-switchbot-art-frame/main/docs/card-preview.webp" alt="The card previewing an image before it's sent to the frame" width="400" align="top">
</p>

The first picture is with [**Show frame image**](#showing-the-current-image)
turned on; it's off by default.

The integration serves and loads its own card, so there's no resource to add.
It does what `show_image` does, so it needs the same SwitchBot Cloud
integration and account. Anyone who can use the dashboard can send images, as
long as their Home Assistant user may control the Local images sensor.

To add it, edit a dashboard, select **Add card** and choose **SwitchBot Art
Frame**. Its options can be set in the visual editor or in YAML:

```yaml
type: custom:switchbot-art-frame-card
entity: sensor.art_frame_eeff_local_images
```

Options:

- `entity` (required): the frame's Local images sensor;
- `fit`: `fill` (default; crops the image to fill the frame) or `fit` (shows
  the whole image with borders). This can also be switched on the card;
- `background`: what fills the borders and any transparent areas: `white`
  (default), `black`, `blur` or a colour such as `"#0a1a2f"` (in YAML, the
  quotes are needed), as for [`show_image`](#show_image). This can also be
  changed on the card;
- `title`: the card's heading (default "Art Frame");
- `show_image_count`: `false` to hide how many images the frame holds (default
  `true`);
- `show_frame_image`: `true` to show a picture of the image on display
  (default `false`). See [Showing the current image](#showing-the-current-image);
- `frame_image_style`: how that picture is shown: `framed` (default), `full`,
  `fixed`, `backdrop` or `footer`. See [Styles](#styles);
- `frame_image_size`: that picture's size: `small`, `medium` or `large`
  (default). Not used by the `fixed` style.

In a dashboard's sections view, the card's width and height can be set on its
**Layout** tab. It can be as narrow as half a section. With a height set, the
picture fills the space it's given and `frame_image_size` isn't used.

The card uses the [size and orientation](#size-and-orientation) set for the
frame. `size` (`13.3`, `7.3` or `31.5`) and `orientation` (`portrait` or
`landscape`) in a card's YAML override them; remove them from a card set up
with version 0.8 or earlier to have it follow the frame's settings.

The card shows how many images the frame holds. Select **Choose an image** (an icon in the
top right when the card shows the current image) and pick a PNG or JPEG to open a preview at the
frame's shape, then select **Upload**, **Change** to choose another
image, or **Cancel** to close it. If the frame is full, a line above the
buttons warns that the upload will replace its oldest image.

With **Fill**, drag the preview to choose which part of the image is kept, and
use the **Zoom** slider to enlarge it, up to three times. The arrow keys also
move the image once the preview is selected. With **Fit**, choose what fills
the borders. With an image that has transparent areas, the background can be
chosen for **Fill** too.

The preview is what is sent. The card resizes the image in the browser to the frame's resolution (for the
13.3" frame, 1200×1600, or 1600×1200 in landscape) and sends it as a PNG if
that fits under the upload limit, or as a JPEG otherwise. On the 31.5" frame
a detailed photo may need a fairly low JPEG quality to fit, and one that
still doesn't fit is refused with an error. Sending takes about a minute, and
the card counts down the three minutes after which it gives up. Once the image
is on the frame, a green tick appears beside the card's title for 30 seconds.

The card uploads the image to the integration as a file (to
`/api/switchbot_art_frame/show_image`) rather than calling `show_image`, so
the image isn't passed around as action data, and the file isn't kept on Home
Assistant.

### Showing the current image

With **Show frame image** on (`show_frame_image: true`), the card shows the
image on display and changes with it, whether it was changed from Home
Assistant, the SwitchBot app or the frame itself. This needs a
[SwitchBot account](#switchbot-account-optional): the frame can't send its
images back over Bluetooth, so the picture comes from the frame's album in
SwitchBot's cloud. It is SwitchBot's copy of the image, before the frame
reduces it to its ink colours.

Select the picture to see it larger. In the larger view, select the picture
to zoom in and out, or pinch or scroll, and drag to move around. Close it with
the **Close** button, Esc, the back button or by selecting the space beside the
picture.

#### Styles

**Style** (`frame_image_style`) sets how the picture is shown. None of the
styles crops it.

- **Framed** (`framed`, the default): in its frame and mount, to the real
  proportions of the frame's size.
- **Full picture** (`full`): the picture fills the card, with the title over the
  bottom of it.
- **Fixed shape** (`fixed`): the card is always 4:3, so several frames of
  different sizes or orientations line up. A picture of another shape fades into
  a blurred copy of itself at the sides.
- **Backdrop** (`backdrop`): the picture in front of a dark, blurred copy of
  itself.
- **Footer** (`footer`): the picture fills the top of the card, with the title
  below.

**Size** (`frame_image_size`) makes the picture smaller in every style but Fixed
shape. In Full picture and Footer, a blurred copy fills the space at the sides.

<p>
  <img src="https://raw.githubusercontent.com/se0siris/ha-switchbot-art-frame/main/docs/card-styles.webp" alt="The same image in each of the five styles: Framed, Full picture, Fixed shape, Backdrop and Footer" width="820">
</p>

#### Where the picture comes from

If you change the image in the SwitchBot app, close the app afterwards: the
card may not update while the app is still connected to the frame.

If the picture is upside down, check the frame's size in the integration's
settings, as the sizes store their pictures differently. The direction for
31.5" frames in landscape is an assumption. If yours is set to the right size
and the picture is still upside down, please
[open an issue](https://github.com/se0siris/ha-switchbot-art-frame/issues).

A picture is downloaded the first time a card asks for it, then kept in
`.cache/switchbot_art_frame` in Home Assistant's config folder, which backups
leave out. It is deleted after its image leaves the frame, or when the
integration's entry is removed. Turning the option off doesn't delete pictures
already saved. If no card has the option on, nothing is downloaded.

When there's no picture to show, the card says why. If SwitchBot can't be
reached, the integration waits five minutes before trying again, and longer
after each further failure, up to an hour.

## How it works

The integration uses three channels:

- **Bluetooth**, through the core SwitchBot integration's device: reading the
  frame's status, showing and deleting images, and starting a download.
- **SwitchBot's public Cloud API**, through the SwitchBot Cloud integration:
  uploading an image (`uploadImage`, with an image URL or base64 data).
- **SwitchBot's private app API**, with the optional account: listing and
  deleting entries in the frame's cloud album, which is how `show_image`
  finds the ID SwitchBot assigned to an upload, and how the card finds the
  picture of the image on display. The pictures themselves are downloaded from
  SwitchBot's storage (Amazon S3), at addresses the album gives.

The Bluetooth commands were captured from the SwitchBot app with an Android
Bluetooth HCI snoop log and decrypted with the frame's key:

```
570F7A0102{image_id}     delete image   (reply: 01 <image_id> 1E)
570F7A00                 start Wi-Fi (the app's comment: "trigger device to connect")
570F7A0101{image_id}     download pending cloud image, store as image_id
570F7B00                 download progress (state 0 idle, 1 busy, 2 done, 3 failed)
570F7A02{image_id}       show image     (already in PySwitchbot)
5702                     status         (already in PySwitchbot)
```

The private API calls (host `wonderlabs.<region>.api.switchbot.net`, after
logging in at `account.api.switchbot.net`) all take `deviceID` (the frame's
MAC address) and `groupID` (its SwitchBot home):

```
device/artframe/api/v1/images/list          album: id, imageIndex, status (0 pending, 1 synced),
                                            mainImageUrl, angle (to turn it upright: clockwise, or anticlockwise for 7.3")
device/artframe/api/v1/images/delete        {imageIndexList, deleteAll}
productbiz/v1/slideshow/syncDeletedImages   {imageIndexes, deleteAll}
```

## Caveats

- It relies on internals of the core SwitchBot integration and PySwitchbot
  (the coordinator in `runtime_data`, and private device methods such as
  `_send_command`), and of the SwitchBot Cloud integration (its API client's
  `_request`, for uploads).
  A Home Assistant update could break it; the fix is usually small.
- New images still come from SwitchBot's cloud: the frame downloads them over
  its own Wi-Fi. If SwitchBot's servers or private API change or go away,
  adding images stops working. Images already on the frame are unaffected.
- SwitchBot rejects uploads larger than about 1 MiB.
- Without an account, a Bluetooth delete doesn't reach SwitchBot's cloud, and
  the app shows the image as waiting to sync.
- If the core SwitchBot entry reloads, this integration reloads with it.

## Tests

The development dependencies are pinned in `pyproject.toml` and `uv.lock`.
With [uv](https://docs.astral.sh/uv/):

```
uv sync
uv run pytest
```

The tests use a simulated frame that answers commands the way an Art Frame
does.
