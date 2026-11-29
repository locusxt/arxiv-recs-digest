const {execFileSync} = require('node:child_process');
module.exports = () => JSON.parse(execFileSync('python3', ['blog_data.py'], {encoding: 'utf8', maxBuffer: 128 * 1024 * 1024}));
