export interface DiffLine {
  /** Its place in the diff. */
  id: number;
  kind: 'same' | 'removed' | 'added';
  text: string;
}

/** A run of unchanged lines that isn't worth showing. */
export interface DiffFold {
  id: number;
  kind: 'fold';
  count: number;
}

/** The lines of `from` and `to` in order, each once: a changed line is one removed
 * and one added. Built on their longest common subsequence. */
export function lineDiff(from: string, to: string): DiffLine[] {
  const a = from.split('\n');
  const b = to.split('\n');
  // common[i][j]: how many lines a[i..] and b[j..] share, in order.
  const common = Array.from({ length: a.length + 1 }, () => new Array<number>(b.length + 1).fill(0));
  for (let i = a.length - 1; i >= 0; i--) {
    for (let j = b.length - 1; j >= 0; j--) {
      common[i][j] = a[i] === b[j] ? common[i + 1][j + 1] + 1 : Math.max(common[i + 1][j], common[i][j + 1]);
    }
  }
  const diff: DiffLine[] = [];
  const add = (kind: DiffLine['kind'], text: string) => diff.push({ id: diff.length, kind, text });
  let i = 0;
  let j = 0;
  while (i < a.length || j < b.length) {
    if (i < a.length && j < b.length && a[i] === b[j]) {
      add('same', a[i++]);
      j++;
    } else if (j === b.length || (i < a.length && common[i + 1][j] >= common[i][j + 1])) {
      add('removed', a[i++]);
    } else {
      add('added', b[j++]);
    }
  }
  return diff;
}

/** `diff` with each run of over `longest` unchanged lines cut to its first and last. */
export function foldUnchanged(diff: DiffLine[], longest: number): (DiffLine | DiffFold)[] {
  const folded: (DiffLine | DiffFold)[] = [];
  let run: DiffLine[] = [];
  function endRun() {
    if (run.length > longest) folded.push(run[0], { id: run[1].id, kind: 'fold', count: run.length - 2 }, run[run.length - 1]);
    else folded.push(...run);
    run = [];
  }
  for (const line of diff) {
    if (line.kind === 'same') {
      run.push(line);
    } else {
      endRun();
      folded.push(line);
    }
  }
  endRun();
  return folded;
}
