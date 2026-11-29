module.exports = class {
  data() { return {permalink: 'paper-index.json', eleventyExcludeFromCollections: true}; }
  render({journal}) {
    return JSON.stringify(journal.posts.map(p => ({
      id: p.id, title: p.heading, date: p.day, topic: p.topic,
      text: [p.heading, p.title, ...(p.authors || []), ...(p.institutions || []), p.reason, p.summary, ...(p.tags || []), p.topic, p.id].join(' ')
    })));
  }
};
