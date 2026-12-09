declare module 'diff-match-patch' {
  export const DIFF_DELETE: -1
  export const DIFF_INSERT: 1
  export const DIFF_EQUAL: 0

  export type Diff = [-1 | 0 | 1, string]

  export class diff_match_patch {
    diff_main(text1: string, text2: string, checklines?: boolean): Diff[]
    diff_cleanupSemantic(diffs: Diff[]): void
    diff_linesToChars_(text1: string, text2: string): {
      chars1: string
      chars2: string
      lineArray: string[]
    }
    diff_charsToLines_(diffs: Diff[], lineArray: string[]): void
  }
}
