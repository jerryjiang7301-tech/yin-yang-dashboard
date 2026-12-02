// Presentation translation only; internal IDs remain compatible with the original scene.
const labels = document.getElementById('labels');
const translations = [['阳盘', 'Yang'], ['阴盘', 'Yin'], ['待分类', 'Unassigned'], ['待拆分', 'Awaiting groups'], ['只', ' stocks'], ['待', ' pending ']];
function translate(node) {
  if (node.nodeType === Node.TEXT_NODE) {
    let text = node.nodeValue;
    for (const [from, to] of translations) text = text.split(from).join(to);
    if (text !== node.nodeValue) node.nodeValue = text;
  } else for (const child of node.childNodes) translate(child);
}
const empty = document.getElementById('empty');
const observer = new MutationObserver(records => records.forEach(record => {
  if (record.type === 'characterData') translate(record.target);
  for (const node of record.addedNodes) translate(node);
}));
observer.observe(labels, {subtree:true, childList:true, characterData:true});
observer.observe(empty, {subtree:true, childList:true, characterData:true});
translate(labels); translate(empty);
