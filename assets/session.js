'use strict';

const kioskSession = (() => {
  // The launcher writes the capability outside the updatable release tree.
  function load(service) {
    if (location.protocol !== 'file:' || window !== window.top ||
        !document.querySelector('meta[name="x230-release"]')) return null;
    return new Promise(resolve => {
      const script = document.createElement('script');
      script.src = '../' + service + '-session.js?' + Date.now();
      script.onload = () => {
        const { port, key } = script.dataset;
        script.remove();
        resolve(/^\d{1,5}$/.test(port) && /^[a-f0-9]{64}$/.test(key) ? { port, key } : null);
      };
      script.onerror = () => {
        script.remove();
        resolve(null);
      };
      document.head.append(script);
    });
  }

  function post(session, action) {
    return fetch('http://127.0.0.1:' + session.port + '/' + action, {
      method: 'POST',
      body: session.key,
      credentials: 'omit',
      referrerPolicy: 'no-referrer',
      redirect: 'error',
      signal: AbortSignal.timeout(12000),
    });
  }

  return { load, post };
})();
