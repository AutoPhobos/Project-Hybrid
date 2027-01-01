const $ = (id) => document.getElementById(id);
const socket = new WebSocket(`ws://${location.host}/ws`);
const send = (action) => socket.send(JSON.stringify({ action, simulated: $('simulated').checked }));

for (const action of ['start', 'connect', 'disconnect', 'stop']) $(action).onclick = () => send(action);
addEventListener('keydown', (event) => {
  if (event.code !== 'Space') return;
  event.preventDefault();   // otherwise space also clicks the focused button
  send('stop');
});

socket.onmessage = (message) => {
  const { events, ...status } = JSON.parse(message.data);
  $('status').textContent = JSON.stringify(status, null, 2);
  $('events').textContent = events.toReversed().join('\n');
};
socket.onclose = () => { $('status').textContent = 'The app is not running. Start it again and reload this page.'; };
