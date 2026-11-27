import ReactDOM from 'react-dom/client';
import App from './app/App';
import './styles/global.css';

// Intentionally no React.StrictMode here: the V0.12 scene engine owns imperative
// canvas/DOM listeners and must mount exactly once in development and production.
ReactDOM.createRoot(document.getElementById('root')!).render(<App />);
