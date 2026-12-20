# Samsung Multi Room for Home Assistant

[![Home Assistant Marketplace custom repository](https://img.shields.io/badge/Marketplace-custom%20repository-blue.svg?style=for-the-badge)](https://www.home-assistant.io/integrations/marketplace/)

A custom integration that controls Samsung multiroom speakers and soundbars over your local network. You can turn
them on and off, set and mute the volume, pick the source, control playback, play announcements and audio files, and
set a sleep timer. It also shows what an internet radio station is playing.

It works with devices that answer Samsung's multiroom API on port 55001, such as the
[HW-K650](https://www.samsung.com/us/televisions-home-theater/home-theater/sound-bars/samsung-hw-k650-soundbar-w-wireless-subwoofer-hw-k650-za/)
and
[HW-MS650](https://www.samsung.com/us/televisions-home-theater/home-theater/sound-bars/sound--premium-soundbar-hw-ms650-za/)
soundbars and the WAM multiroom speakers.

## What you get

Each speaker becomes a device with a media player entity, and a subwoofer level sensor if it has a subwoofer.

| Feature | Notes |
|---|---|
| Turn on and off | Only for speakers that can be switched over the network (see [Options](#options)) |
| Volume, volume up and down, mute | The volume scale follows the **Maximum volume** option |
| Source | The sources chosen in the options. When you add a speaker, they're filled in from what it reports |
| Play, pause, next, previous | For music the speaker streams, over Wi-Fi or Bluetooth. The speaker doesn't report whether it's playing, so the media player shows as on rather than playing or paused |
| Play audio | Text-to-speech announcements, audio files and media from **Media** in Home Assistant (see [Announcements and audio files](#announcements-and-audio-files)) |
| Sleep timer | The `samsung_multi_room.set_sleep_timer` and `samsung_multi_room.clear_sleep_timer` actions |
| Subwoofer level | A sensor with the level the speaker reports while it's on. It can only be read: the speaker's API has no documented way to change it |
| Now playing | Station name and picture while internet radio (such as TuneIn) plays |
| Device details | Model and firmware version, as the speaker reports them |

## Installation

### From the Marketplace (Home Assistant 2026.11 and newer)

1. Go to **Settings → Marketplace**.
2. Add `https://github.com/AndreiArdelean1/ha_samsung_multi_room` as a custom repository with the type
   **Integration**. Adding a custom repository asks you to sign in with GitHub.
3. Find **Samsung Multi Room** in the Marketplace and download it.
4. Restart Home Assistant.

### By hand

The integration needs Home Assistant 2026.10 or newer. Download `samsung_multi_room.zip` from the
[latest release](https://github.com/AndreiArdelean1/ha_samsung_multi_room/releases/latest) and unpack it into
`custom_components/samsung_multi_room` in your Home Assistant configuration folder:

```bash
mkdir -p custom_components/samsung_multi_room
cd custom_components/samsung_multi_room
wget https://github.com/AndreiArdelean1/ha_samsung_multi_room/releases/latest/download/samsung_multi_room.zip
unzip samsung_multi_room.zip && rm samsung_multi_room.zip
```

Then restart Home Assistant.

## Setup

[![Add the Samsung Multi Room integration to your Home Assistant.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=samsung_multi_room)

Or go to **Settings → Devices & services → Add integration** and pick **Samsung Multi Room**.

Enter the speaker's IP address. Leave the port at 55001 unless you know your speaker uses another one. The speaker
must be on when you add it. If its address changes later, Home Assistant usually notices through DHCP and updates
it. If it doesn't (for example when the speaker is on a cable and reports a different MAC address), give the speaker
a fixed address in your router, then open the integration's menu (⋮) and choose **Reconfigure**.

### Options

Use the integration's **Configure** button to change these.

| Option | Default | What it does |
|---|---|---|
| Maximum volume | 40, or the speaker's top volume if that's lower | The speaker's volume level that 100 % in Home Assistant stands for. Many soundbars go up to 100, which is far too loud. |
| Power on and off | on | Turn it off for speakers that can't be switched on and off over the network. They then show as on while they report a source, and as off otherwise. |
| Sources | The ones the speaker reports; Bluetooth, HDMI 1, HDMI 2, Optical and Wi-Fi for a speaker that doesn't say | The sources you can choose from. Pick the ones your speaker has. |

The source names in the media player are the speaker's own: `aux`, `bt`, `hdmi`, `hdmi1`, `hdmi2`, `optical`,
`soundshare` (TV SoundConnect) and `wifi`. Use them in automations, for example:

```yaml
action: media_player.select_source
target:
  entity_id: media_player.soundbar
data:
  source: hdmi1
```

### Announcements and audio files

The speaker plays audio from a URL, so it can speak text-to-speech messages and play chimes or other audio files.
It switches itself on to play. For example, an announcement:

```yaml
action: tts.speak
target:
  entity_id: tts.home_assistant_cloud
data:
  media_player_entity_id: media_player.soundbar
  message: The washing machine is done.
```

Or an audio file in your `www` folder:

```yaml
action: media_player.play_media
target:
  entity_id: media_player.soundbar
data:
  media_content_id: /local/doorbell.mp3
  media_content_type: music
```

The speaker fetches the audio itself, so it must be able to reach Home Assistant at its local address (set under
**Settings → System → Network**). Older speakers may not play HTTPS URLs or every audio format: MP3 over HTTP is the
safest choice.

### Sleep timer

```yaml
action: samsung_multi_room.set_sleep_timer
target:
  entity_id: media_player.soundbar
data:
  minutes: 30
```

`samsung_multi_room.clear_sleep_timer` cancels it.

### Moving from YAML

Earlier versions were set up in `configuration.yaml`. When Home Assistant starts with that configuration, the
speaker is imported into the UI: its name, maximum volume and power setting carry over, and its entity id stays the
same as long as the name does. A repair then asks you to remove the `samsung_multi_room` entry from
`configuration.yaml`. If the speaker doesn't answer during the import, the repair says so. Turn the speaker on and
restart Home Assistant, or add the speaker from the UI.

## Troubleshooting

- **The source stays the same while the TV is the source.** Many soundbars don't answer the source query while an
  external device, such as the TV over HDMI-CEC, is playing. The integration then keeps showing the last source it
  read.
- **Turning on takes a few seconds.** A speaker in standby often ignores the first requests while its network wakes
  up. The integration sends the command again, every other time with the speaker's "switch on first" flag, and waits
  up to 15 seconds for the speaker to report that it's on.
  If it still doesn't, the action fails with an error. A speaker that has dropped off the network entirely can't be
  woken this way: if it has a network standby setting, turn that on.
- **The speaker shows as off although it's on.** A speaker that doesn't answer counts as off, because many stop
  answering in standby. Check that its address hasn't changed, and use **Reconfigure** if it has.
- **Reporting a problem:** open an [issue](https://github.com/AndreiArdelean1/ha_samsung_multi_room/issues) and
  attach the integration's diagnostics (device page → ⋮ → Download diagnostics). They include the speaker's answers
  to the integration's requests, with its IP and MAC addresses removed. A log with debug logging turned on for the
  integration helps too.

## Contributing

Pull requests are welcome. For a new feature, open an issue first so we can agree on the approach.

```bash
pip install -r requirements_test.txt
ruff check . && ruff format --check .
pytest
```

The tests run the integration in a real Home Assistant instance against a fake speaker.

### Releasing

Publish a GitHub release with a tag such as `2.0.0`. The **Publish Workflow** writes the tag into `manifest.json`
and attaches `samsung_multi_room.zip` to the release.

## Credits

This project began as a fork of [ha_samsung_multi_room](https://github.com/dariornelas/ha_samsung_multi_room).
Arkadiusz Buras wrote the original integration in 2017, Dario Ornelas (@dariornelas) carried it on, and @square-spade
contributed to it. Thanks to all of them. The speaker's API is described in
[WAM_API_DOC](https://github.com/bacl/WAM_API_DOC/blob/master/API_Methods.md).

## License

[MIT](LICENSE). The original copyright notice is kept, and every release zip includes it, as the license requires.

This integration isn't made, endorsed or supported by Samsung. Use it at your own risk.
