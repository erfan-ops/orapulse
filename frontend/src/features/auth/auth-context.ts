import { createContext } from 'react'
import type { AuthenticatedUser } from '../../api/client'

export interface AuthContextValue {
  user: AuthenticatedUser | null
  csrfToken: string | null
  loading: boolean
  error: string | null
  login: (username: string, password: string) => Promise<void>
  logout: () => Promise<void>
  refresh: () => Promise<void>
}

export const AuthContext = createContext<AuthContextValue | null>(null)
