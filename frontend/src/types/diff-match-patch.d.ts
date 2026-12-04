declare module 'diff-match-patch' {
  export const DIFF_DELETE: -1
  export const DIFF_INSERT: 1
  export const DIFF_EQUAL: 0

  export type Diff = [-1 | 0 | 1, string]

  export default class DiffMatchPatch {
    diff_main(text1: string, text2: string, checklines?: boolean): Diff[]
    diff_cleanupSemantic(diffs: Diff[]): void
  }
}
