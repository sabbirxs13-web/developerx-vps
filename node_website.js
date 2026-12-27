// DeveloperX sample Node website — Run korle log-e URL asbe, notun browser tab-e khulbe.
const http = require('http');
const PORT = 3000;
const server = http.createServer((req, res) => {
  res.writeHead(200, {'Content-Type': 'text/html; charset=utf-8'});
  res.end(`<html><head><title>DeveloperX Node Website</title>
  <style>body{font-family:sans-serif;background:#0b1120;color:#e2e8f0;padding:40px}h1{color:#38bdf8}</style></head>
  <body><h1>Node Website OK</h1><p>DeveloperX theke run hoyeche. Path: ${req.url}</p></body></html>`);
});
server.listen(PORT, '127.0.0.1', () => {
  console.log(`Node website running at http://localhost:${PORT}/`, );
  console.log('NODE_WEBSITE_READY');
});
