import { describe, expect, it } from 'vitest';
import { pageWindow } from './pagination.component';

describe('pageWindow', () => {
  it('counts the first page', () => {
    expect(pageWindow(25, 0, 20)).toEqual({ page: 1, pages: 2, from: 1, to: 20, total: 25, hasPrev: false, hasNext: true });
  });

  it('counts a partial last page', () => {
    expect(pageWindow(25, 20, 20)).toMatchObject({ page: 2, pages: 2, from: 21, to: 25, hasPrev: true, hasNext: false });
  });

  it('shows nothing for an empty list, still as page 1 of 1', () => {
    expect(pageWindow(0, 0, 10)).toMatchObject({ page: 1, pages: 1, from: 0, to: 0, hasPrev: false, hasNext: false });
  });

  it('keeps a skip past the end on the last page', () => {
    expect(pageWindow(23, 40, 10)).toMatchObject({ page: 3, pages: 3, from: 21, to: 23 });
  });

  it('treats a bad limit as one row per page', () => {
    expect(pageWindow(3, 0, 0)).toMatchObject({ page: 1, pages: 3, from: 1, to: 1 });
  });
});
