// Runs Python in a worker, so that the page stays usable while Pyodide loads and while a trainer is built.
// It tells the page {progress}, then {ready} or {failed}, and answers each request {id, ...} with {id, reply} or {id, error}.
import { loadPyodide } from './pyodide/pyodide.mjs';

// Pyodide loads its big files with fetch(), but reports no progress. So count the bytes on their way.
const COUNTED = ['pyodide/pyodide.asm.wasm', 'pyodide/python_stdlib.zip', 'pyodide/pyodide-lock.json', 'app.zip'];
let total = Infinity;
let loaded = 0;
const plainFetch = self.fetch.bind(self);
self.fetch = async (...args) => {
  const response = await plainFetch(...args);
  if(!response.ok || !response.body) return response;
  const count = new TransformStream({transform(chunk, out){
    loaded += chunk.byteLength; out.enqueue(chunk);
    self.postMessage({progress: Math.min(1, loaded / total)});
  }});
  return new Response(response.body.pipeThrough(count), {status: response.status, headers: response.headers});
};

async function load(path){
  const response = await fetch(path);
  if(!response.ok) throw new Error(`${path}: ${response.status}`);
  return response.arrayBuffer();
}

async function start(){
  const sizes = await (await plainFetch('./sizes.json')).json();
  total = COUNTED.reduce((sum, name) => sum + sizes[name], 0);
  const [pyodide, app] = await Promise.all([loadPyodide(), load('./app.zip')]);
  pyodide.unpackArchive(app, 'zip', {extractDir: '/app'});
  return pyodide.runPython('import sys; sys.path.insert(0, "/app")\nfrom builder import trainer\ntrainer.handle_request');
}

// No await outside a function here: a request that arrives before self.onmessage is set would be lost.
const answer = start();
answer.then(() => self.postMessage({ready: true}), e => self.postMessage({failed: String(e.message || e)}));
self.onmessage = async ({data}) => {
  try{ self.postMessage({id: data.id, reply: JSON.parse((await answer)(JSON.stringify(data)))}); }
  catch(e){ self.postMessage({id: data.id, error: String(e.message || e)}); }
};
