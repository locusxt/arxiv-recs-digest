module.exports = function (config) {
  config.setNunjucksEnvironmentOptions({autoescape: true});
  config.addPassthroughCopy({'blog/assets': 'assets'});
  config.addFilter('dayOnly', value => String(value || '').slice(0, 10));
  return {dir: {input: 'blog', output: '_site'}};
};
