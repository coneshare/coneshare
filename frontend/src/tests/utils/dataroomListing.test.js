import { describe, it, expect } from 'vitest';
import { mergeDataroomListing } from '../../utils/dataroomListing';

const item = (id, name = id, type = 'document') => ({ id, name, type });

describe('mergeDataroomListing', () => {
  const previous = [item('a'), item('b'), item('c')];

  it('uses the new listing when there is nothing to keep', () => {
    const next = [item('a')];
    expect(mergeDataroomListing(null, next, true)).toBe(next);
    expect(mergeDataroomListing(previous, next, false)).toBe(next);
  });

  it('updates the first page and keeps later pages when the order is unchanged', () => {
    const next = [item('a', 'renamed'), item('b')];
    expect(mergeDataroomListing(previous, next, true)).toEqual([...next, item('c')]);
  });

  it.each([
    ['added', [item('new'), item('a')]],
    ['reordered', [item('b'), item('a')]],
    ['removed', [item('b'), item('c')]],
    ['replaced by another type', [item('a', 'a', 'folder'), item('b')]],
  ])('drops later pages when an item was %s', (_, next) => {
    expect(mergeDataroomListing(previous, next, true)).toBe(next);
  });
});
