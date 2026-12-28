const assert = require('node:assert/strict')
const { readFileSync } = require('node:fs')
const { dirname, join } = require('node:path')
const test = require('node:test')
const { runInNewContext } = require('node:vm')

function mountPanel(page = 'tasks', checkpoint = false) {
  const source = readFileSync(join(dirname(process.argv[2]), page + '.js'), 'utf8')
  const h = (type, props, children) => ({ type, props, children })
  const ref = value => ({ value })
  const watchers = []
  const vue = {
    h,
    ref,
    reactive: value => value,
    nextTick: () => Promise.resolve(),
    shallowRef: ref,
    computed: get => ({ get value() { return get() } }),
    defineComponent: declaration => declaration,
    watch: (source, callback) => watchers.push(() => callback(source.value)),
  }
  const antd = new Proxy({}, { get: (_, name) => name === 'Space' ? { Compact: 'Compact' } : name })
  const blocks = { BasicInfoBlock: { props: ['heading'] }, ConfigSourceBlock: 'source',
    GameBindingBlock: 'binding', DeclarativeGroup: 'group' }
  const host = checkpoint ? {
    usePanel(panel, options) {
      assert.equal(options.checkpoint, true)
      return { ...panel, editPhase: 'draft' }
    },
  } : undefined
  const component = runInNewContext(source + '\n__AUTO_MAS_PLUGIN_MODULE__', {
    __AUTO_MAS_HOST__: { vue, antd, blocks, ui: antd, controls: {}, icons: {}, host },
  })
  const writes = []
  const phases = []
  const persisted = {
    info: { mode: 'shared', name: 'Whimbox', root_path: 'old' },
    run: { hard_time_limit: 90, proxy_times_limit: 3, use_admin: true },
    updates: { takeover_enabled: true, scripts_enabled: false },
    one_dragon: { if_run_all_accounts: false },
    task: {
      tasks: '{}',
      options: '{"count":2,"other":true}',
      catalog: JSON.stringify({ options: [
        { key: 'count', field_type: 'int', default: 1 },
        { key: 'other', field_type: 'bool', default: true },
        { key: 'target', field_type: 'select', default: 'a', options: ['a', 'b'] },
      ] }),
    },
  }
  let leaveGuard
  const panel = {
    target: { scriptId: 's' },
    groups: ref([]),
    locked: ref(false),
    busy: ref(false),
    values: ref(structuredClone(persisted)),
    fieldErrors: ref({}),
    t: key => key,
    notify() { if (this.rejectNotice) throw new Error('notification unavailable') },
    registerBeforeLeave(guard, options) {
      if (checkpoint) assert.equal(options.checkpoint, true)
      leaveGuard = guard
    },
    pickPath: async () => ({ code: 'unavailable' }),
    async request(method, path, body) {
      assert.equal(checkpoint, false)
      assert.equal(path, '/whimbox/validate-install-path')
      return { ok: true, data: { code: body.path === 'valid folder' ? 200 : 400 } }
    },
    async saveConfig(changes, phase) {
      phases.push(phase)
      if (phase === 'draft' && this.draftBarrier) await this.draftBarrier
      if (this.locked.value || this.busy.value) return { ok: false, message: 'read only' }
      const copied = JSON.parse(JSON.stringify(changes))
      for (const { group, field, value } of copied) this.values.value[group][field] = value
      if (phase === 'draft') return { ok: true }
      const dirty = copied.filter(({ group, field, value }) => persisted[group][field] !== value)
      writes.push(...dirty)
      if (dirty.length && this.rejectWrite) return { ok: false, message: 'save rejected' }
      for (const { group, field, value } of dirty) persisted[group][field] = value
      return { ok: true }
    },
  }
  const render = component.setup({ panel })
  function* nodes(node) {
    if (!node) return
    if (Array.isArray(node)) {
      for (const child of node) yield* nodes(child)
      return
    }
    yield node
    yield* nodes(node.children?.default?.() ?? node.children)
  }

  return {
    panel,
    writes,
    phases,
    persisted,
    control(type, index = 0) { return [...nodes(render())].filter(node => node.type === type)[index]?.props },
    guard() { return leaveGuard({ signal: new AbortController().signal }) },
    setLocked(locked) {
      panel.locked.value = locked
      return Promise.all(watchers.map(update => update()))
    },
    async leave(confirmed) {
      const confirm = async () => {
        if (panel.locked.value || panel.busy.value) throw new Error('read only')
        return { confirmed }
      }
      // The host checks its own draft even if a plugin guard throws.
      const allowed = await Promise.resolve().then(() => leaveGuard({ confirm })).catch(() => true)
      return allowed !== false && (confirmed || JSON.stringify(panel.values.value) === JSON.stringify(persisted))
    },
  }
}

test('stages consecutive step, loop and option changes without a write on blur', async () => {
  const { panel, control, phases, guard } = mountPanel('tasks', true)
  const { task, one_dragon } = panel.values.value
  const options = task.catalog
  task.catalog = JSON.stringify({ steps: [{ key: 'first' }, { key: 'second' }] })
  const first = control('Switch', 1).onChange(false)
  assert.equal(control('Switch', 2).disabled, false)
  await control('Switch', 2).onChange(true)
  await first
  await control('Switch').onChange(true)
  assert.deepEqual(JSON.parse(task.tasks), { first: false, second: true })
  assert.equal(one_dragon.if_run_all_accounts, true)
  task.catalog = options
  control('InputNumber')['onUpdate:value'](0)
  await control('InputNumber').onBlur()
  await control('Switch').onChange(false)
  await control('Select').onChange('b')
  assert.equal(await guard(), true)
  assert.deepEqual(JSON.parse(task.options), { count: 0, other: false, target: 'b' })
  assert.deepEqual(phases, Array(6).fill('draft'))
})

test('passes the checkpoint panel to host account and game controls', () => {
  const basic = mountPanel('basic-info', true)
  assert.equal(basic.control('source').panel.editPhase, 'draft')
  basic.panel.values.value.info.mode = 'native'
  assert.equal(basic.control('source').showQuickConfig, true)
  assert.equal(mountPanel('script', true).control('binding').panel.editPhase, 'draft')
})

test('script switches resolve their labels and hints under the host script scope', () => {
  const { panel, control } = mountPanel('script')
  panel.groups.value = [{ name: 'run', hints: [{ field: 'failure_replay_enabled', editable: true }] }]
  const catalog = JSON.parse(readFileSync(join(dirname(process.argv[2]), '../i18n/zh-CN.json'), 'utf8'))
  const resolved = new Set()
  panel.t = key => {
    const path = key.startsWith('panel.') ? key : 'script.config.' + key
    const text = catalog['plugins.whimbox_adapter.' + path]
    if (text) resolved.add(text)
    return text ?? key
  }
  assert.equal(control('Switch', 2)['aria-label'], '运行前更新脚本仓库')
  assert.equal(control('Switch')['aria-label'], 'OBS 失败回放')
  for (const field of ['updates.scripts_enabled', 'run.failure_replay_enabled']) {
    assert.ok(resolved.has(catalog['plugins.whimbox_adapter.script.config.' + field + '.tip']))
  }
})

test('leaves installation path validation to the host submission, including after a revert', async () => {
  const { panel, control, guard, phases } = mountPanel('script', true)
  const { info, run, updates } = panel.values.value
  await control('Input')['onUpdate:value'](' ')
  assert.equal(await guard(), false)
  await control('Input')['onUpdate:value']('new name')
  control('Input').onBlur()
  control('InputNumber')['onUpdate:value'](null)
  control('InputNumber').onBlur()
  assert.equal(control('InputNumber').value, 90)
  await control('InputNumber', 1)['onUpdate:value'](0)
  control('Select').onChange(false)
  control('Switch').onChange(false)
  assert.equal(control('Switch', 1).checked, false)
  control('Switch', 1).onChange(true)
  assert.equal(info.name, 'new name')
  assert.equal(run.proxy_times_limit, 0)
  assert.equal(run.use_admin, false)
  assert.equal(updates.takeover_enabled, false)
  assert.equal(updates.scripts_enabled, true)
  assert.equal(await guard(), true)
  await control('PathPickerField').onPick()
  await control('Input', 1)['onUpdate:value']('missing')
  assert.equal(await guard(), true)
  assert.equal(info.root_path, 'missing')
  await control('Input', 1)['onUpdate:value']('old')
  assert.equal(await guard(), true)
  assert.equal(info.root_path, 'old')
  assert.ok(phases.every(phase => phase === 'draft'))
})

test('older hosts still check a manual path before committing it', async () => {
  const { control, phases, persisted } = mountPanel('script')
  await control('PathPickerField').onPick()
  control('Input', 1)['onUpdate:value']('missing')
  await control('Button').onClick()
  assert.deepEqual(phases, [])
  control('Input', 1)['onUpdate:value'](' valid folder ')
  await control('Button').onClick()
  assert.equal(persisted.info.root_path, 'valid folder')
  assert.deepEqual(phases, ['commit'])
})

test('older hosts keep committing script settings on blur', async () => {
  const { control, persisted, phases } = mountPanel('script')
  control('Input')['onUpdate:value']('renamed')
  assert.equal(persisted.info.name, 'Whimbox')
  await control('Input').onBlur()
  assert.equal(persisted.info.name, 'renamed')
  assert.deepEqual(phases, ['commit'])
})

test('preserves and merges an unaccepted option when the configuration lock changes', async () => {
  const { panel, control, writes, persisted, leave, setLocked } = mountPanel()
  assert.equal(control('InputNumber').value, 2)
  let releaseDraft
  panel.draftBarrier = new Promise(resolve => { releaseDraft = resolve })
  control('InputNumber')['onUpdate:value'](0)

  setLocked(true)
  releaseDraft()
  assert.equal(control('InputNumber').disabled, true)
  await control('InputNumber').onBlur()
  assert.deepEqual(writes, [])
  persisted.task.options = panel.values.value.task.options = '{"count":3,"other":false}'

  assert.equal(control('InputNumber').value, 0)
  assert.equal(await leave(true), false)
  panel.rejectNotice = true
  assert.equal(await leave(true), false)
  panel.rejectNotice = false
  await setLocked(false)
  assert.equal(control('InputNumber').value, 0)
  assert.deepEqual(JSON.parse(panel.values.value.task.options), { count: 0, other: false })
  assert.deepEqual(JSON.parse(persisted.task.options), { count: 3, other: false })
  assert.deepEqual(writes, [])
  assert.equal(control('Alert'), undefined)
  assert.equal(await leave(false), false)
  await control('InputNumber').onBlur()
  assert.deepEqual(writes, [{ group: 'task', field: 'options', value: '{"count":0,"other":false}' }])
  assert.equal(control('Alert'), undefined)
  assert.equal(await leave(false), true)

  control('InputNumber')['onUpdate:value'](null)
  assert.equal(control('InputNumber').value, null)
  await control('InputNumber').onBlur()
  assert.deepEqual(JSON.parse(persisted.task.options), { other: false })
  assert.equal(control('InputNumber').value, 1)
})

for (const [type, key, prop, value] of [
  ['Switch', 'other', 'checked', false],
  ['Select', 'target', 'value', 'b'],
]) {
  test('leaves a failed ' + type + ' edit in the host draft for the host Save action', async () => {
    const { panel, control, writes, persisted, leave } = mountPanel()
    panel.rejectWrite = true
    await control(type).onChange(value)
    assert.equal(control(type)[prop], value)
    assert.notEqual(JSON.parse(persisted.task.options)[key], value)
    assert.equal(await leave(false), false)

    panel.rejectWrite = false
    const draft = panel.values.value.task.options
    await panel.saveConfig([{ group: 'task', field: 'options', value: draft }], 'commit')
    assert.equal(JSON.parse(persisted.task.options)[key], value)
    assert.equal(writes.length, 2)
    assert.deepEqual(writes[0], writes[1])
    assert.equal(await leave(false), true)
  })
}
