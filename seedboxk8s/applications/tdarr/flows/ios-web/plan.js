const fs = require('fs').promises;
const path = require('path');

/**
 * Return the current file and variables on the selected workflow branch.
 *
 * Args:
 *   args: Workflow context to pass through unchanged.
 *   outputNumber: 1 to continue conversion, 2 to skip it.
 */
function result(args, outputNumber) {
  return {
    outputFileObj: args.inputFileObj,
    outputNumber,
    variables: args.variables,
  };
}

/** Log why conversion is skipped and return output 2. */
function skip(args, message) {
  args.jobLog('Skipping: ' + message);
  return result(args, 2);
}

/** Return whether audio already meets the AAC-LC stereo copy policy. */
function canCopyAudio(stream) {
  return stream.codec_name === 'aac'
    && stream.profile === 'LC'
    && Number(stream.channels) === 2
    && Number(stream.sample_rate) <= 48000;
}

/**
 * Return whether video meets the H264 copy policy.
 *
 * Args:
 *   video: Probed stream metadata.
 *   width, height: Numerically coerced dimensions to check.
 */
function canCopyVideo(video, width, height) {
  return video.codec_name === 'h264' && video.pix_fmt === 'yuv420p'
    && width <= 1920 && height <= 1080 && width % 2 === 0 && height % 2 === 0
    && Number(video.level) > 0 && Number(video.level) <= 42;
}

/**
 * Build video output options for stream copy or bounded H264 QSV encoding.
 *
 * Args:
 *   copyVideo: Whether the existing video can be retained unchanged.
 * Returns:
 *   FFmpeg options for the first output video stream.
 */
function videoOutputArgs(copyVideo) {
  if (copyVideo) {
    return ['-c:v:0', 'copy'];
  }
  const scaleFilter = [
    "scale=w='min(1920,iw)'",
    "h='min(1080,ih)'",
    'force_original_aspect_ratio=decrease',
    'force_divisible_by=2',
  ].join(':');
  const videoFilter = [
    scaleFilter,
    'format=nv12',
    'hwupload=extra_hw_frames=64',
  ].join(',');
  return [
    '-c:v:0', 'h264_qsv', '-global_quality:v:0', '23',
    '-look_ahead:v:0', '0', '-preset:v:0', 'medium',
    '-profile:v:0', 'high', '-level:v:0', '4.2',
    '-filter:v:0', videoFilter,
  ];
}

/**
 * Build copy or AAC-LC stereo encoding options for an output audio stream.
 *
 * Args:
 *   stream: Probed audio metadata used to choose copy or encoding.
 *   audioIndex: Audio-only output index, not the input stream index.
 * Returns:
 *   FFmpeg options scoped to that output audio stream.
 */
function audioOutputArgs(stream, audioIndex) {
  if (canCopyAudio(stream)) {
    return ['-c:a:' + audioIndex, 'copy'];
  }
  return [
    '-c:a:' + audioIndex, 'aac', '-profile:a:' + audioIndex, 'aac_low',
    '-ac:a:' + audioIndex, '2', '-ar:a:' + audioIndex, '48000', '-b:a:' + audioIndex, '192k',
  ];
}

/**
 * Check whether an MP4 has a moov atom before any media data.
 *
 * Args:
 *   source: File path; non-MP4 extensions are rejected without opening.
 * Returns:
 *   Whether a moov atom is reached before mdat or an unreadable atom header.
 * Throws:
 *   Filesystem errors from opening, inspecting, or closing the file.
 */
async function hasMp4Faststart(source) {
  if (path.extname(source).toLowerCase() !== '.mp4') {
    return false;
  }
  // moov before mdat allows progressive startup; bounded reads avoid movie payload.
  const handle = await fs.open(source, 'r');
  try {
    const size = (await handle.stat()).size;
    const header = Buffer.alloc(16);
    for (let offset = 0; offset + 8 <= size;) {
      const {bytesRead} = await handle.read(header, 0, 16, offset);
      if (bytesRead < 8) {
        break;
      }
      const type = header.toString('ascii', 4, 8);
      if (type === 'moov') {
        return true;
      }
      if (type === 'mdat') {
        break;
      }
      let length = header.readUInt32BE(0);
      if (length === 1) {
        if (bytesRead < 16) {
          break;
        }
        length = Number(header.readBigUInt64BE(8));
      }
      if (!Number.isSafeInteger(length) || length < 8 || offset + length > size) {
        break;
      }
      offset += length;
    }
  } finally {
    await handle.close();
  }
  return false;
}

/**
 * Plan a conservative iOS/web conversion without discarding unsupported content.
 *
 * Args:
 *   args: Tdarr context containing the original file, probe data, and command.
 * Returns:
 *   Output 1 with encoding options and source identity, or output 2 to skip.
 * Throws:
 *   Unsupported-input and filesystem errors requiring manual handling.
 */
async function planConversion(args) {
  const source = path.resolve(args.originalLibraryFile._id);
  const resolvedSource = await fs.realpath(source);
  // Trailing separators exclude prefix siblings such as /media/MoviesArchive.
  const roots = ['/media/Movies/', '/media/TdarrTestMovies/'];
  if (!roots.some((root) => source.startsWith(root) && resolvedSource.startsWith(root))) {
    return skip(args, 'outside the conversion/test roots; archival files are excluded');
  }
  if (resolvedSource !== source) {
    throw new Error('Symlinked sources require manual handling');
  }
  if (/["\\\r\n]/.test(source)) {
    throw new Error('Filename needs manual CLI quoting');
  }
  const file = args.inputFileObj;
  if (path.resolve(file._id) !== source) {
    throw new Error('Expected the original input file');
  }

  const streams = file.ffProbeData?.streams;
  if (!Array.isArray(streams)) {
    throw new Error('Missing FFprobe streams');
  }
  const videos = streams.filter((stream) => stream.codec_type === 'video');
  const audios = streams.filter((stream) => stream.codec_type === 'audio');
  const subtitles = streams.filter((stream) => stream.codec_type === 'subtitle');
  if (videos.length !== 1 || Number(videos[0].disposition?.attached_pic) === 1) {
    throw new Error('Multiple video tracks or embedded artwork require manual handling');
  }
  const video = videos[0];
  // Without tone mapping, conservatively exclude HDR to avoid information loss.
  const hdrText = JSON.stringify({
    transfer: video.color_transfer,
    primaries: video.color_primaries,
    tag: video.codec_tag_string,
    sideData: video.side_data_list,
    tracks: file.mediaInfo?.track,
  });
  if (/smpte2084|arib-std-b67|bt2020|dovi|dolby vision|dvhe|dvh1|hdr10|hlg/i.test(hdrText)) {
    return skip(args, 'HDR/Dolby Vision/wide-gamut source; no tone mapping in this flow');
  }
  // Unsupported tracks need manual handling rather than silent information loss.
  if (streams.some((stream) => !['video', 'audio', 'subtitle'].includes(stream.codec_type))) {
    throw new Error('Attachments/data streams require manual handling; nothing will be dropped');
  }
  if (subtitles.some((stream) => stream.codec_name !== 'mov_text')) {
    throw new Error('Non-MP4 subtitles require sidecar extraction/manual handling first');
  }
  if (!audios.length) {
    throw new Error('No audio tracks; inspect manually');
  }
  if (video.field_order && !['progressive', 'unknown'].includes(video.field_order)) {
    throw new Error('Interlaced video requires a deinterlacing policy');
  }
  if (video.sample_aspect_ratio && !['1:1', 'N/A', '0:1'].includes(video.sample_aspect_ratio)) {
    throw new Error('Anamorphic video requires manual handling');
  }
  const rotated = Number(video.tags?.rotate || 0) !== 0
    || (video.side_data_list || []).some((sideData) => Number(sideData.rotation || 0) !== 0);
  if (rotated) {
    throw new Error('Rotated video requires manual handling');
  }
  const width = Number(video.width);
  const height = Number(video.height);
  const rateParts = String(video.avg_frame_rate || video.r_frame_rate).split('/').map(Number);
  const fps = rateParts[0] / (rateParts[1] || 1);
  const duration = Number(file.ffProbeData?.format?.duration);
  if (!(width > 0 && height > 0 && fps > 0 && fps <= 60 && duration > 0)) {
    throw new Error('Missing/unsupported dimensions, frame rate (>60), or duration');
  }

  // Keep compliant H264 and AAC unchanged to avoid generation loss.
  const copyVideo = canCopyVideo(video, width, height);
  const copyAudio = audios.every(canCopyAudio);
  const faststart = await hasMp4Faststart(source);
  if (copyVideo && copyAudio && faststart) {
    return skip(args, 'already compatible, including MP4 faststart');
  }

  const stat = await fs.stat(source);
  args.variables.seedboxSource = {
    path: source,
    size: stat.size,
    mtimeMs: stat.mtimeMs,
    ino: stat.ino,
    dev: stat.dev,
    duration,
    audioCount: audios.length,
    subtitleCount: subtitles.length,
  };

  const command = args.variables.ffmpegCommand;
  command.container = 'mp4';
  command.shouldProcess = true;
  command.overallOuputArguments = ['-map_metadata', '0', '-map_chapters', '0', '-movflags', '+faststart'];
  if (!copyVideo) {
    // QSV encoding needs uploaded frames after software decoding/scaling.
    command.overallInputArguments = [
      '-init_hw_device', 'vaapi=va:/dev/dri/renderD128',
      '-init_hw_device', 'qsv=qs@va', '-filter_hw_device', 'qs',
    ];
  }
  let audioIndex = 0;
  for (const stream of command.streams) {
    if (stream.codec_type === 'video') {
      stream.outputArgs = videoOutputArgs(copyVideo);
    } else if (stream.codec_type === 'audio') {
      const outputAudioIndex = audioIndex++;
      stream.outputArgs = audioOutputArgs(stream, outputAudioIndex);
    } else {
      stream.outputArgs = ['-c:s', 'copy'];
    }
  }
  args.jobLog('Video: ' + (copyVideo ? 'copy' : 'H264 QSV ICQ 23')
    + '; retaining all audio tracks as AAC-LC stereo and all supported subtitles');
  return result(args, 1);
}

module.exports = planConversion;
