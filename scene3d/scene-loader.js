/* Keep scope selection usable when an office PC cannot create a WebGL2 context. */
(() => {
  function script(src, ready) {
    const s = document.createElement('script');
    s.src = src;
    if (ready) s.onload = ready;
    document.head.append(s);
  }
  const gl = document.createElement('canvas').getContext('webgl2');
  if (gl) {
    gl.getExtension('WEBGL_lose_context')?.loseContext();
    window.mapRenderer = '3D (WebGL2)';
    script('scene.js');
    return;
  }
  window.mapRenderer = '2D (no WebGL2)';
  document.getElementById('tools').style.display = 'none';
  const host = document.getElementById('view');
  host.style.cssText = 'overflow:auto;padding:8px;color:#27483c;';
  host.setAttribute('aria-label','2D region map');
  const header = document.createElement('strong');
  header.textContent = '2D region map / 平面区域图';
  const grid = document.createElement('div');
  grid.style.cssText = 'display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:6px';
  host.replaceChildren(header,grid);
  window.setSelectedScope = scope => {
    for (const tile of grid.querySelectorAll('button')) {
      const selected = tile.dataset.scope === scope;
      tile.setAttribute('aria-pressed', String(selected));
      tile.style.background = selected ? '#f2cf58' : '#fff';
    }
  };
  script('qrc:///qtwebchannel/qwebchannel.js', () => {
    new QWebChannel(qt.webChannelTransport, channel => {
      const bridge = channel.objects.foundation;
      bridge.stateChanged.connect(value => {
        const state = JSON.parse(value);
        grid.replaceChildren();
        for (const [key, plane] of [['yang','阳盘'],['yin','阴盘']]) {
          const column = document.createElement('section');
          const title = document.createElement('p');
          title.textContent = key === 'yang' ? 'Yang / 阳' : 'Yin / 阴';
          column.append(title);
          for (const m of state.modules || []) {
            const tile = document.createElement('button');
            tile.type = 'button';
            tile.dataset.scope = plane + '|' + m.id;
            tile.style.cssText = 'width:100%;margin:2px 0;padding:5px;color:#28463b;border:1px solid #acbeb5;border-radius:3px;text-align:left';
            tile.textContent = m.name + ' · ' + m[key];
            tile.title = m.id;
            tile.disabled = state.mode !== 'emergence';
            tile.onclick = () => bridge.selectScope(tile.dataset.scope);
            column.append(tile);
          }
          grid.append(column);
        }
        window.setSelectedScope(state.selectedScope);
        requestAnimationFrame(() => bridge.appliedRevision(state._revision || 0));
      });
      bridge.ready();
    });
  });
})();
