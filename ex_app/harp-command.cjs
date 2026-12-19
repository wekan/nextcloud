#!/usr/local/bin/node
const fs = require('node:fs');
const path = require('node:path');

const command = path.basename(process.argv[1]);
const args = process.argv.slice(2);
try {
  if (command === 'cat') {
    if (!args.length || args.some(arg => arg.startsWith('-'))) throw new Error('Expected file paths');
    for (const file of args) process.stdout.write(fs.readFileSync(file));
  } else if (command === 'mkdir') {
    const recursive = args[0] === '-p';
    const directories = recursive ? args.slice(1) : args;
    if (!directories.length || directories.some(dir => dir.startsWith('-'))) throw new Error('Expected directory paths');
    for (const dir of directories) fs.mkdirSync(dir, { recursive });
  } else {
    throw new Error(`Unsupported command: ${command}`);
  }
} catch (error) {
  console.error(`${command}: ${error.message}`);
  process.exitCode = 1;
}
