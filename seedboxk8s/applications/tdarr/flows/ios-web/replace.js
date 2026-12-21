const fs = require('fs').promises;
const constants = require('fs').constants;
const path = require('path');

const SOURCE_IDENTITY_KEYS = ['size', 'mtimeMs', 'ino', 'dev'];

/**
 * Compare size, modification time, inode, and device with the planned source.
 *
 * Args:
 *   stat: Current or captured source filesystem metadata.
 *   expected: Source identity saved before conversion.
 * Returns:
 *   Whether every recorded identity field still matches exactly.
 */
function matchesOriginalIdentity(stat, expected) {
  return SOURCE_IDENTITY_KEYS.every((key) => stat[key] === expected[key]);
}

/**
 * Install staged output without clobbering concurrent files, retaining recovery on failure.
 *
 * Args:
 *   args: Tdarr context with the converted file and saved original identity.
 * Returns:
 *   Output 1 naming the installed file; cleanup failures are logged, not retried.
 * Throws:
 *   Identity or installation errors; failed rollback leaves recovery files logged.
 */
async function replaceOriginal(args) {
  const expected = args.variables.seedboxSource;
  if (!expected) {
    throw new Error('Missing original identity');
  }
  const source = expected.path;
  const target = path.join(path.dirname(source), path.basename(args.inputFileObj._id));
  if (args.originalLibraryFile._id !== source || await fs.realpath(source) !== source
    || !matchesOriginalIdentity(await fs.stat(source), expected)) {
    throw new Error('Source changed before replacement');
  }
  // Stage on the destination filesystem. Never copy into an existing media inode.
  const staging = await fs.mkdtemp(path.join(path.dirname(source), '.tdarr-replace-'));
  const output = path.join(staging, 'output.mp4');
  const backup = path.join(staging, 'original');
  let originalCaptured = false;
  let outputInstalled = false;
  try {
    await fs.copyFile(args.inputFileObj._id, output, constants.COPYFILE_EXCL);
    await fs.chmod(output, (await fs.stat(source)).mode & 0o777);
    // Staging may be slow enough for the source to change since the initial check.
    if (await fs.realpath(source) !== source || !matchesOriginalIdentity(await fs.stat(source), expected)) {
      throw new Error('Source changed while staging output');
    }
    // Capture first, then verify what was actually captured, closing the slow-copy gap.
    await fs.rename(source, backup);
    originalCaptured = true;
    const capturedSourceStat = await fs.lstat(backup);
    if (!capturedSourceStat.isFile() || !matchesOriginalIdentity(capturedSourceStat, expected)) {
      throw new Error('Captured source changed');
    }
    // link() fails if a concurrent writer creates the destination; it never overwrites it.
    await fs.link(output, target);
    outputInstalled = true;
    if (!matchesOriginalIdentity(await fs.stat(backup), expected)) {
      throw new Error('Original changed during installation');
    }
  } catch (error) {
    if (originalCaptured && !outputInstalled) {
      try {
        // Restore without overwriting a concurrently created source path.
        await fs.link(backup, source);
        await fs.unlink(backup);
        originalCaptured = false;
      } catch (restoreError) {
        args.jobLog('Original retained for manual recovery at ' + backup + ': ' + restoreError.message);
      }
    }
    if (!originalCaptured) {
      await fs.unlink(output).catch(() => {});
      await fs.rmdir(staging).catch(() => {});
    } else {
      args.jobLog('Preserving recovery directory: ' + staging);
    }
    throw error;
  }
  // A cleanup failure must not retry an already successful installation.
  try {
    await fs.unlink(backup);
    await fs.unlink(output);
    await fs.rmdir(staging);
  } catch (error) {
    args.jobLog('Replacement succeeded; inspect leftover recovery directory ' + staging + ': ' + error.message);
  }
  return {
    outputFileObj: {
      _id: target,
    },
    outputNumber: 1,
    variables: args.variables,
  };
}

module.exports = replaceOriginal;
