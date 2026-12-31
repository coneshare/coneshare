/**
 * Merge a freshly fetched listing of a dataroom folder into the one already shown.
 *
 * A refetch returns only the first page. Pages loaded earlier are kept when the new
 * page still lines up with the start of the previous listing, and dropped otherwise,
 * because items may have been added, removed, or reordered since.
 */
export function mergeDataroomListing(previous, next, hasMore) {
  if (!hasMore || !previous || previous.length <= next.length) return next;
  const isSamePrefix = next.every((item, index) => (
    item.type === previous[index].type && String(item.id) === String(previous[index].id)
  ));
  return isSamePrefix ? [...next, ...previous.slice(next.length)] : next;
}
