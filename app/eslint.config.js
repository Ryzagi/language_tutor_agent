const { defineConfig } = require('eslint/config');
const expo = require('eslint-config-expo/flat');

module.exports = defineConfig([
  expo,
  { ignores: ['dist/*', 'ios/*', 'android/*'] },
  // The compiler checks these, and the plugin reads some libraries' types wrongly.
  { rules: { 'import/namespace': 'off', 'import/named': 'off' } },
]);
