/** The tests run what the phone runs: the sources as the React Compiler leaves them. Expo's own preset leaves it out. */
const { transform } = require('jest-expo/jest-preset');

const source = '\\.[jt]sx?$';
const [babel, options] = transform[source];

module.exports = {
  preset: 'jest-expo',
  transform: { [source]: [babel, { ...options, caller: { ...options.caller, supportsReactCompiler: true } }] },
  setupFiles: ['./jest.setup.ts'],
  moduleNameMapper: { '^@/(.*)$': '<rootDir>/src/$1' },
  testMatch: ['**/*.test.ts?(x)'],
  resolver: 'react-native-reanimated/jest/resolver.js',
};
