import express from 'express';
import path from 'path';
import { createServer as createViteServer } from 'vite';
import { apiRouter } from './server/routes/apiRouter';

async function startServer() {
  const app = express();
  const PORT = 3000;

  app.use(express.json());

  // 1. Mount Modular API Router Protocol Layer
  app.use('/api', apiRouter);

  // 2. Vite Middleware or Static Production
  if (process.env.NODE_ENV !== 'production') {
    const vite = await createViteServer({
      server: { middlewareMode: true },
      appType: 'spa',
    });
    app.use(vite.middlewares);
  } else {
    const distPath = path.join(process.cwd(), 'dist');
    app.use(express.static(distPath));
    app.get('*', (req, res) => {
      res.sendFile(path.join(distPath, 'index.html'));
    });
  }

  app.listen(PORT, '0.0.0.0', () => {
    console.log(`QuantPro Trading Engine server running on http://0.0.0.0:${PORT}`);
  });
}

startServer();
