/** Return whether the output lacks exactly one compatible H264 video stream. */
function hasUnsupportedVideo(videos) {
  return videos.length !== 1 || videos[0].codec_name !== 'h264'
    || videos[0].pix_fmt !== 'yuv420p'
    || !(videos[0].width <= 1920 && videos[0].height <= 1080)
    || !(Number(videos[0].level) > 0 && Number(videos[0].level) <= 42);
}

/** Return whether audio count changed or any stream violates the AAC-LC policy. */
function hasUnsupportedAudio(audios, expectedCount) {
  return audios.length !== expectedCount || audios.some((stream) => stream.codec_name !== 'aac'
    || stream.profile !== 'LC' || Number(stream.channels) !== 2
    || !(Number(stream.sample_rate) <= 48000));
}

/** Return whether subtitle count changed or any stream is not MP4 text. */
function hasUnsupportedSubtitles(subtitles, expectedCount) {
  return subtitles.length !== expectedCount
    || subtitles.some((stream) => stream.codec_name !== 'mov_text');
}

/** Return whether duration is nonpositive or drifts beyond the larger of 2s and 0.1%. */
function hasInvalidDuration(duration, expectedDuration) {
  return !(duration > 0)
    || Math.abs(duration - expectedDuration) > Math.max(2, expectedDuration * 0.001);
}

/**
 * Rescan the produced file and verify compatibility, track counts, and duration.
 *
 * Args:
 *   args: Tdarr context with the output file, scanner, and saved source metadata.
 * Returns:
 *   Output 1 with the freshly scanned file and existing variables.
 * Throws:
 *   Missing-output, scanner, or validation errors; the original is unchanged.
 */
async function validateOutput(args) {
  const expected = args.variables.seedboxSource;
  if (!expected || args.inputFileObj._id === expected.path) {
    throw new Error('No converted output');
  }
  if (!args.scanIndividualFile) {
    throw new Error('Tdarr file scanner unavailable');
  }
  // Cached metadata may describe the original, not the file actually produced.
  const file = await args.scanIndividualFile(args.inputFileObj, {
    mediaInfoScan: true,
    exifToolScan: false,
    closedCaptionScan: false,
  });
  const streams = file.ffProbeData?.streams || [];
  const videos = streams.filter((stream) => stream.codec_type === 'video');
  const audios = streams.filter((stream) => stream.codec_type === 'audio');
  const subtitles = streams.filter((stream) => stream.codec_type === 'subtitle');
  const duration = Number(file.ffProbeData?.format?.duration);
  if (hasUnsupportedVideo(videos)
    || hasUnsupportedAudio(audios, expected.audioCount)
    || hasUnsupportedSubtitles(subtitles, expected.subtitleCount)
    || hasInvalidDuration(duration, expected.duration)) {
    throw new Error('Output failed compatibility/stream-count/duration checks; original unchanged');
  }
  return {
    outputFileObj: file,
    outputNumber: 1,
    variables: args.variables,
  };
}

module.exports = validateOutput;
