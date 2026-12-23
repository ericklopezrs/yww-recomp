# Compatibility

## This fork

See "Tested" and "Not tested" in the [README](../README.md). The rest of this page records the original
author's (cat99sky) observations, made **before** this fork's changes; they have not been repeated here.

## Original author's observations

The following observations come from Japanese v32 development builds on SteamOS x86-64 with Radeon RX 7900 XT. They describe the scenes that were actually checked; independent reproduction using the public build driver is welcome.

| Area | Observed behavior |
| --- | --- |
| World 1-1 | Completed on a development build at 1×, including platform knitting and the goal. A new process read the resulting save and entered 1-2. |
| Archive loading and saves | Concurrent archive header reads and positioned save writes were fixed. The character and distant scenery also needed GPU corrections. [Runtime changes](https://github.com/cat99sky/twilight-princess-hd-recomp/pull/3) |
| Frame pacing | A timed 1-1 route showed recurrent amiibo-worker stalls and first-use shader compilation stalls. The runtime includes polling and shader-cache changes. [Measurements and test method](https://github.com/cat99sky/twilight-princess-hd-recomp/blob/657f057fbd78bbe3e7c596eaccf75103c0238f2a/docs/yww-steamos-frame-pacing.md) |
| World map | The Japanese build uses its own 60 Hz map timing path. [Timing change](https://github.com/cat99sky/twilight-princess-hd-recomp/pull/8) |
| World 1-4 | A room transition was checked after the unbound Vulkan sampled-image fix. This check covered the first blue door. [Renderer fix](https://github.com/cat99sky/twilight-princess-hd-recomp/pull/9) |

The local build profile targets the 60 Hz baseline. Other regions, whole-game completion, co-op and performance on Steam Deck's integrated GPU have yet to be verified with this profile. The separate 120 Hz development experiment depends on additional motion-timing changes and is outside this build. A 3× internal rendering setting alone does not establish the display's final output resolution or frame rate.

## Reporting a result

Include the build-driver revision, runtime commit, RPX digest, OS, GPU and driver; specify the world, stage, display mode, render scale and steps to reproduce. For a save regression, describe whether you exited the process and relaunched before loading. For timing, report the scene, sampling interval, frame-time distribution and whether the measurement is a game swap counter or actual presentation. A short, redacted diagnostic excerpt is enough. Keep game files, generated C, saves and GPU captures local.
