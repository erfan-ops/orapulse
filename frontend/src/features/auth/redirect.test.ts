import { describe, expect, it } from 'vitest'
import { safeInternalPath } from './redirect'

describe('safe post-login redirect', () => {
  it('accepts a local path and rejects absolute or protocol-relative destinations', () => {
    expect(safeInternalPath('/databases')).toBe('/databases')
    expect(safeInternalPath('//evil.example')).toBeNull()
    expect(safeInternalPath('https://evil.example')).toBeNull()
    expect(safeInternalPath(null)).toBeNull()
  })
})
