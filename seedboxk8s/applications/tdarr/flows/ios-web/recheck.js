const fs = require('fs').promises;
const path = require('path');

const SOURCE_IDENTITY_KEYS = ['size', 'mtimeMs', 'ino', 'dev'];

/**
 * Reject source changes and destination collisions before replacement.
 *
 * Args:
 *   args: Tdarr context with the original path, output path, and saved identity.
 * Returns:
 *   Output 1 with the current file and variables unchanged.
 * Throws:
 *   Identity, output-name, collision, or filesystem errors blocking replacement.
 */
async function recheckSource(args) {
  const expected = args.variables.seedboxSource;
  const source = args.originalLibraryFile._id;
  if (!expected || source !== expected.path || await fs.realpath(source) !== expected.path) {
    throw new Error('Source moved or became a symlink while processing/reviewing');
  }
  // Processing and manual review may outlive the source version we planned for.
  const stat = await fs.stat(source);
  if (SOURCE_IDENTITY_KEYS.some((key) => stat[key] !== expected[key])) {
    throw new Error('Source changed while processing/reviewing; refusing replacement');
  }
  const target = path.join(path.dirname(source), path.basename(args.inputFileObj._id));
  if (path.extname(target).toLowerCase() !== '.mp4'
    || path.basename(target, '.mp4') !== path.basename(source, path.extname(source))) {
    throw new Error('Unexpected output basename/container');
  }
  const collisionPaths = [
    target + '.tmp',
    source + '.partial.old',
    ...(target === source ? [] : [target]),
  ];
  for (const candidate of collisionPaths) {
    try {
      await fs.lstat(candidate);
    } catch (error) {
      if (error.code === 'ENOENT') {
        continue;
      }
      throw error;
    }
    throw new Error('Destination/stale work file exists: ' + candidate);
  }
  return {
    outputFileObj: args.inputFileObj,
    outputNumber: 1,
    variables: args.variables,
  };
}

module.exports = recheckSource;
