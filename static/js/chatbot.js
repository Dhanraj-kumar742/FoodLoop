const FAQ = [
  { words: ['donate', 'post', 'add'], answer: 'Register as a donor, then choose Create New Donation and fill in the food, portions, address and deadline.' },
  { words: ['accept', 'claim', 'order', 'ngo'], answer: 'Verified NGOs open Find Food, choose a donation, press Accept Donation and complete the CAPTCHA.' },
  { words: ['code', 'pickup', 'collect'], answer: 'The NGO shows its 6-digit pickup code and the donor enters it to verify the handover.' },
  { words: ['verify', 'verified', 'approve'], answer: 'An admin approves new NGO accounts before they can accept food.' },
  { words: ['expire', 'deadline', 'late'], answer: 'Donations past their pickup deadline expire automatically and cannot be accepted.' },
  { words: ['safe', 'safety', 'hygiene'], answer: 'Only donate fresh, covered food. Keep it hot or chilled until collection.' },
  { words: ['map', 'near', 'location'], answer: 'Open the map on Find Food to see pickup areas. Exact addresses appear after acceptance.' }
];

const chatLog = $('#chat-log');
const chatInput = $('#chat-in');

function localAnswer(question) {
  const text = question.toLowerCase();
  for (const item of FAQ) {
    for (const word of item.words) {
      if (text.includes(word)) return item.answer;
    }
  }
  return 'I can help with donating, accepting food, pickup codes, verification and deadlines.';
}

function addChatMessage(text, fromUser) {
  const message = document.createElement('p');
  message.textContent = text;
  if (fromUser) message.className = 'me';
  chatLog.append(message);
  chatLog.scrollTop = chatLog.scrollHeight;
}

$('#chat-btn').addEventListener('click', function (event) {
  const isOpen = $('#chat').classList.toggle('open');
  event.target.setAttribute('aria-expanded', isOpen);
});

$('#chat-form').addEventListener('submit', async function (event) {
  event.preventDefault();
  const question = chatInput.value.trim();
  if (!question) return;

  addChatMessage(question, true);
  chatInput.value = '';

  let reply = null;
  try {
    const data = await api('/api/chat', { q: question });
    reply = data.a;
  } catch (error) {
    console.warn('AI is not available');
  }
  addChatMessage(reply || localAnswer(question));
});

addChatMessage('Hi! Ask me how to donate or accept food.');
