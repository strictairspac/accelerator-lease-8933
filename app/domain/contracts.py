PROFILE = {'title': '交格共享算力·批作业租期推荐',
 'direction': '拓扑可达与编译迁移开销',
 'summary': '科研算力值班员在多个共享池为小型语义模型批作业挑完整机时。必须匹配编译器、节点及可迁移开销，并在抢占后立即重查空档。',
 'object': '共享算力批作业的显存拓扑、编译版本和时间段租约',
 'outcome': '带可重现开机起止、版本迁移时间和可确认租约的资源池推荐',
 'workflow': ['提交作业模型与显存占用。', '找到兼容的重复编译路径。', '计算完整空档和迁移开销。', '按比对的开机时间租赁。', '下个作业查询自动改走其他空档。']}

RECORDS = [{'id': 'GP-T1',
  'kind': 'pool',
  'models': ['bert-tiny'],
  'nodes': 4,
  'memory': 64,
  'compiler': '7.2',
  'topology': 'direct',
  'start': 70,
  'end': 360,
  'visible': True,
  'version': 1},
 {'id': 'GP-F2',
  'kind': 'pool',
  'models': ['bert-tiny'],
  'nodes': 4,
  'memory': 64,
  'compiler': '8.0',
  'topology': 'paired',
  'start': 85,
  'end': 360,
  'visible': True,
  'version': 1},
 {'id': 'GP-N5',
  'kind': 'pool',
  'models': ['bert-tiny'],
  'nodes': 4,
  'memory': 16,
  'compiler': '7.2',
  'topology': 'direct',
  'start': 70,
  'end': 360,
  'visible': True,
  'version': 1},
 {'id': 'GP-INIT', 'kind': 'lease', 'pool': 'GP-T1', 'active': True, 'start': 70, 'end': 105}]

POLICY = {'migration': {'7.2': ['8.0']}, 'migration_minutes': 5, 'limit': 10}

OTHER_POLICY = {'migration': {'7.2': ['8.0']}, 'migration_minutes': 8, 'limit': 10}

DEMOS = [({'model': 'bert-tiny', 'compiler': '7.2', 'nodes': 2, 'memory': 40, 'earliest': 110, 'minutes': 70},
  'GP-T1'),
 ({'model': 'bert-tiny', 'compiler': '8.0', 'nodes': 2, 'memory': 40, 'earliest': 110, 'minutes': 70},
  'GP-F2'),
 ({'model': 'bert-tiny',
   'compiler': '7.2',
   'nodes': 2,
   'memory': 100,
   'earliest': 110,
   'minutes': 70},
  None)]

COMMANDS = {'book_compute': '按当前机时区间和资源版本确认租赁。', 'release_compute': '注销指定租赁回执，释放占用。'}
