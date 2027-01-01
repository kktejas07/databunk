// Every picked file must keep a name of its own. Run with: npm run check:names
import assert from 'node:assert/strict';
import { uniquePaths } from '../src/uniquePaths.ts';

const names = (...paths: string[]) => uniquePaths(paths.map((path) => ({ path }))).map((f) => f.path);

assert.deepEqual(names('a', 'b'), ['a', 'b']);
assert.deepEqual(names('a', 'a', 'a'), ['a', '2-a', '3-a']);
assert.deepEqual(names('a', 'a', '2-a'), ['a', '3-a', '2-a']);          // a real "2-a" after the copies
assert.deepEqual(names('2-a', 'a', 'a'), ['2-a', 'a', '3-a']);          // and before them
assert.deepEqual(names('a', 'a', '2-a', '2-a'), ['a', '3-a', '2-a', '2-2-a']);
const many = names(...Array.from({ length: 5000 }, (_, i) => (i % 3 ? 'x' : `${i}-x`)));
assert.equal(new Set(many).size, many.length);
console.log('unique names: ok');
