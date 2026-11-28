import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter } from 'react-router-dom'
import App from './App.jsx'
import { AuthProvider } from './context/AuthContext.jsx'
import { MetaProvider } from './context/MetaContext.jsx'
import './index.css'

// Apply the persisted theme before the first render so navigation, refresh and
// the auth screens all start in the same mode. Light remains the default.
try {
  if (localStorage.getItem('autodesk-theme') === 'dark') {
    document.documentElement.classList.add('dark')
  }
} catch {
  // Storage can be disabled; light mode is still fully usable.
}

createRoot(document.getElementById('root')).render(
  <StrictMode>
    <BrowserRouter>
      <AuthProvider>
        <MetaProvider>
          <App />
        </MetaProvider>
      </AuthProvider>
    </BrowserRouter>
  </StrictMode>,
)