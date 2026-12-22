export class MongoInvoiceRepository {
  constructor(collection) {
    this.collection = collection;
  }

  async initialize() {
    await this.collection.createIndex({ status: 1, createdAt: -1 });
    await this.collection.createIndex({
      "processingJob.status": 1,
      "processingJob.queuedAt": 1,
    });
  }

  async create(invoice) {
    await this.collection.insertOne(invoice);
    return invoice;
  }

  findById(id) {
    return this.collection.findOne({ _id: id });
  }

  async findEventsByInvoiceId(id) {
    const invoice = await this.collection.findOne(
      { _id: id },
      { projection: { auditEvents: 1 } },
    );
    return invoice?.auditEvents ?? null;
  }
}
