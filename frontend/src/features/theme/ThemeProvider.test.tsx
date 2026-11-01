import { act, cleanup, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it } from 'vitest'
import { ThemeProvider, useTheme } from './ThemeProvider'

function ThemeControls() {
  const { theme, toggleTheme } = useTheme()
  return <button type="button" onClick={toggleTheme}>Theme: {theme}</button>
}

afterEach(() => {
  cleanup()
  localStorage.clear()
  delete document.documentElement.dataset.theme
})

describe('ThemeProvider', () => {
  it('defaults to dark, switches explicitly, and persists only the UI preference', async () => {
    const user = userEvent.setup()
    render(<ThemeProvider><ThemeControls /></ThemeProvider>)
    expect(screen.getByRole('button')).toHaveTextContent('Theme: dark')
    expect(document.documentElement.dataset.theme).toBe('dark')

    await user.click(screen.getByRole('button'))
    expect(screen.getByRole('button')).toHaveTextContent('Theme: light')
    expect(document.documentElement.dataset.theme).toBe('light')
    expect(localStorage.getItem('orapulse-theme')).toBe('light')
    expect(sessionStorage.length).toBe(0)
  })

  it('uses a valid saved preference and tolerates blocked local storage', () => {
    localStorage.setItem('orapulse-theme', 'light')
    render(<ThemeProvider><ThemeControls /></ThemeProvider>)
    expect(screen.getByRole('button')).toHaveTextContent('Theme: light')

    cleanup()
    const original = Storage.prototype.getItem
    Storage.prototype.getItem = () => { throw new Error('storage blocked') }
    try {
      render(<ThemeProvider><ThemeControls /></ThemeProvider>)
      expect(screen.getByRole('button')).toHaveTextContent('Theme: dark')
    } finally {
      act(() => { Storage.prototype.getItem = original })
    }
  })
})
