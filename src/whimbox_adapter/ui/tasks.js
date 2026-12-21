var __AUTO_MAS_PLUGIN_MODULE__ = (function () {
  const { vue, antd, ui, controls, icons = {}, host } = globalThis.__AUTO_MAS_HOST__
  const { defineComponent, h, ref, shallowRef, computed, watch } = vue

  function parseJson(raw, fallback) {
    if (typeof raw !== 'string') return fallback
    try {
      return JSON.parse(raw) ?? fallback
    } catch {
      return fallback
    }
  }

  function mergeOptions(raw, edits) {
    const values = new Map(Object.entries(parseJson(raw, {})))
    for (const [key, value] of edits) {
      if (value === null) values.delete(key)
      else values.set(key, value)
    }
    return Object.fromEntries(values)
  }

  return defineComponent({
    name: 'WhimboxTasksPanel',
    props: { panel: { type: Object, required: true } },
    setup(props) {
      const panel = host?.usePanel?.(props.panel, { checkpoint: true }) ?? props.panel
      const t = panel.t
      const savingStep = ref(false)
      const blankOption = ref(null)
      const pendingOptions = shallowRef(null)
      const handoffFailed = ref(false)
      const nativeOnly = computed(() => {
        const info = panel.values.value.info
        return info?.mode === 'native' && !info.if_quick_config
      })
      const disabled = computed(() => nativeOnly.value || panel.locked.value || panel.busy.value || savingStep.value)
      const task = computed(() => panel.values.value.task || {})
      const options = computed(() => nativeOnly.value ? {} : mergeOptions(task.value.options, pendingOptions.value ?? []))
      const stepsEnabled = computed(() => nativeOnly.value ? {} : parseJson(task.value.tasks, {}))
      let attempt

      async function write(field, value, phase = panel.editPhase ?? 'commit', group = 'task') {
        // 未交接的选项由下方的重试提示处理。
        const report = phase === 'commit' || field !== 'options'
        try {
          const result = await panel.saveConfig([{ group, field, value }], phase)
          if (!result.ok && report) panel.notify('error', result.message || t('panel.tasks.saveFailed'))
          return result.ok
        } catch (error) {
          if (report) panel.notify('error', error.message || t('panel.tasks.saveFailed'))
          return false
        }
      }

      async function saveStep(key, value) {
        if (disabled.value) return
        savingStep.value = !panel.editPhase
        try {
          const next = { ...stepsEnabled.value, [key]: value }
          if (value === null) delete next[key]
          await write('tasks', JSON.stringify(next))
        } finally {
          savingStep.value = false
        }
      }

      // 只暂留宿主还未接收的按键补丁。交接后的未保存提示与重试由宿主的保存栏处理。
      function handoffOptions() {
        const edits = pendingOptions.value
        if (!edits) return true
        if (attempt?.edits === edits) return attempt.result
        if (disabled.value) {
          handoffFailed.value = true
          return false
        }
        const result = write('options', JSON.stringify(mergeOptions(task.value.options, edits)), 'draft').then(ok => {
          if (pendingOptions.value === edits) {
            if (ok) pendingOptions.value = null
            handoffFailed.value = !ok
          }
          return ok
        }).finally(() => {
          if (attempt?.edits === edits) attempt = undefined
        })
        attempt = { edits, result }
        return result
      }

      function updateOption(key, value) {
        pendingOptions.value = new Map(pendingOptions.value).set(key, value)
        void handoffOptions()
      }

      async function commitOptions() {
        if (await handoffOptions() && !panel.editPhase && !pendingOptions.value && !disabled.value) {
          await write('options', task.value.options)
        }
      }

      watch(disabled, locked => { if (!locked) return handoffOptions() })
      panel.registerBeforeLeave?.(async () => {
        if (panel.editPhase && attempt) await attempt.result
        if (!pendingOptions.value) return true
        try {
          panel.notify('warning', t('panel.tasks.unstagedOptions'))
        } catch (error) {
          console.warn(error)
        }
        return false
      }, { checkpoint: true })

      function renderOptionControl(option) {
        const effective = options.value[option.key] ?? option.default
        const empty = value => value === '' || value == null
        const update = value => updateOption(option.key, empty(value) ? null : value)
        const save = value => {
          update(value)
          return commitOptions()
        }
        const common = { disabled: disabled.value }
        const display = blankOption.value === option.key ? null : effective
        const input = {
          'onUpdate:value': value => {
            blankOption.value = empty(value) ? option.key : null
            update(value)
          },
          onBlur: () => {
            if (blankOption.value === option.key) blankOption.value = null
            return commitOptions()
          },
          onPressEnter: event => event.target.blur(),
        }
        if (option.field_type === 'bool') {
          return h(antd.Switch, { ...common, checked: effective === true, 'aria-label': option.display, onChange: save })
        }
        if (option.field_type === 'int') {
          return h(antd.InputNumber, {
            ...common,
            ...input,
            ...(option.key === 'ability_plan' ? { min: 1, max: 5, precision: 0 } : {}),
            class: 'whimbox-full-width',
            value: display ?? null,
          })
        }
        if (option.field_type === 'select' || option.field_type === 'multi_select') {
          const multiple = option.field_type === 'multi_select'
          const selected = multiple ? effective ?? [] : [effective, option.default]
          const choices = [...new Set([...option.options, ...selected.filter(value => value != null)])]
          return h(antd.Select, {
            ...common,
            class: 'whimbox-full-width',
            size: 'large',
            mode: multiple ? 'multiple' : undefined,
            allowClear: !multiple,
            showSearch: !multiple && option.options.length > 8,
            optionFilterProp: 'label',
            listHeight: controls.DEFAULT_DROPDOWN_LIST_HEIGHT,
            getPopupContainer: controls.resolvePluginPopupContainer,
            placeholder: t(multiple ? 'panel.tasks.multiSelect' : 'panel.tasks.select'),
            value: multiple ? selected : effective ?? undefined,
            options: choices.map(value => ({ label: value, value })),
            onChange: value => {
              if (multiple) {
                const next = new Set(Array.isArray(value) ? value : [])
                const retained = selected.filter(item => next.delete(item))
                return save([...retained, ...next])
              }
              return save(value)
            },
          })
        }
        return h(antd.Input, {
          ...common,
          ...input,
          class: 'whimbox-task-input',
          size: 'large',
          placeholder: t('panel.tasks.text'),
          value: display ?? '',
        })
      }

      const activeTab = ref('steps')
      const label = key => t('panel.tasks.' + key)
      // 任务和可选值仍由本机奇想盒提供，新增字段直接显示上游描述。
      const fieldName = field => {
        const key = 'panel.tasks.field.' + field.key
        if (panel.locale?.value === 'zh-CN') return field.display
        return panel.translate?.([key]).messages[key] ?? field.display
      }
      const icon = name => h(icons[name], { 'aria-hidden': true })
      const energySection = 'OneDragonEnergyAllocation'
      const flowSections = { pre: 'OneDragonPreCustomSteps', post: 'OneDragonPostCustomSteps' }
      const energyKey = field => energySection + '.' + field
      const itemKey = energyKey('items')

      function saveOption(key, value) {
        if (disabled.value) return
        updateOption(key, value)
        return commitOptions()
      }

      function action(text, handler, glyph, inactive = false) {
        return h(antd.Button, {
          type: 'text', size: 'small', title: text, 'aria-label': text,
          disabled: disabled.value || inactive, onClick: handler,
        }, { default: () => icon(glyph) })
      }

      function reset(key) {
        return Object.hasOwn(options.value, key)
          ? action(label('inherit'), () => saveOption(key, null), 'UndoOutlined')
          : null
      }

      function group(name, glyph, children, actions = []) {
        return h('section', { class: 'wb-group' }, [
          h('div', { class: 'wb-head' }, [h('h3', null, [icon(glyph), name]), ...actions]),
          ...children,
        ])
      }

      function choose(name, values, value, onChange, locked = false) {
        return h(antd.Select, {
          'aria-label': name, value, onChange,
          disabled: disabled.value || locked, showSearch: values.length > 8,
          optionFilterProp: 'label', getPopupContainer: controls.resolvePluginPopupContainer,
          options: values.map(item => typeof item === 'object' ? item : { value: item, label: item }),
        })
      }

      function toggle(name, checked, onChange, locked = false) {
        return h(antd.Switch, {
          'aria-label': name, disabled: disabled.value || locked, checked, onChange,
        })
      }

      function checks(values, selected, onChange, locked = false) {
        return h('div', { class: 'wb-checks' }, values.map(value => {
          const checked = selected.includes(value)
          return h(antd.Checkbox, {
            key: value, checked, disabled: disabled.value || locked,
            onChange: event => onChange(event.target.checked
              ? [...selected, value] : selected.filter(item => item !== value)),
          }, { default: () => value })
        }))
      }

      function renderSteps(cat) {
        const steps = cat.steps.map((step, index) => {
          const changed = Object.hasOwn(stepsEnabled.value, step.key)
          const display = fieldName(step)
          const enabled = stepsEnabled.value[step.key] ?? step.enabled ?? true
          return h('div', { class: 'wb-line', key: step.key }, [
            h('span', { class: 'wb-index' }, String(index + 1)),
            h('span', { class: 'wb-name' }, display),
            changed ? action(label('inherit'), () => saveStep(step.key, null), 'UndoOutlined') : null,
            toggle(display, enabled, flag => saveStep(step.key, flag)),
          ])
        })
        return [
          h('div', { class: 'wb-run' }, [
            h('div', { class: 'wb-line' }, [
              h('span', { class: 'wb-name' }, label('loop')),
              toggle(label('loop'), nativeOnly.value ? cat.run_all_accounts : panel.values.value.one_dragon?.if_run_all_accounts,
                flag => write('if_run_all_accounts', flag, panel.editPhase ?? 'commit', 'one_dragon')),
            ]),
            h('div', { class: 'wb-line' }, [
              h('span', { class: 'wb-name' }, label('closeGame')),
              h('span', { class: 'wb-muted' }, label(nativeOnly.value ? 'native' : 'managed')),
            ]),
          ]),
          h('div', { class: 'wb-steps' }, steps),
        ]
      }

      function orderActions(rows, index, save, fixed = 0) {
        if (index < fixed) return null
        const move = offset => {
          const next = rows.slice()
          next.splice(index + offset, 0, ...next.splice(index, 1))
          save(next)
        }
        return h('div', { class: 'wb-actions' }, [
          action(label('up'), () => move(-1), 'UpOutlined',
            index === fixed || rows[index].count === 'remaining'),
          action(label('down'), () => move(1), 'DownOutlined',
            index === rows.length - 1 || rows[index + 1]?.count === 'remaining'),
          action(label('remove'), () => save(rows.filter((_, i) => i !== index)), 'DeleteOutlined'),
        ])
      }

      function renderEnergy(energy) {
        const rows = options.value[itemKey] ?? energy.values.items
        const save = next => saveOption(itemKey, next)
        const typeName = type => label('energy.' + type)
        const add = kind => {
          const next = rows.slice()
          const position = rows.at(-1)?.count === 'remaining' ? rows.length - 1 : rows.length
          next.splice(position, 0, {
            id: crypto.randomUUID(), type: kind, target: energy.targets[kind][0], count: 1, enabled: true,
          })
          save(next)
        }
        const kinds = Object.keys(energy.targets).filter(kind => kind !== 'weekly' && energy.targets[kind].length)
        const list = rows.map((item, index) => {
          const update = patch => save(rows.map((row, i) => i === index ? { ...row, ...patch } : row))
          const name = typeName(item.type)
          const choices = energy.targets[item.type] ?? []
          const locked = !item.enabled
          let target, count
          if (item.type === 'weekly') {
            const selected = Array.isArray(item.target) ? item.target : [item.target]
            target = checks(choices, selected, value => update({ target: value, enabled: value.length > 0 }), locked && selected.length > 0)
            count = label('eachOnce')
          } else if (item.type === 'zhaoxi') {
            target = label('wishAuto')
          } else {
            const limit = goal => item.type === 'monster' && goal === '无畏心芒' ? 3 : 99
            target = choose(name, choices, item.target, value => update({
              target: value, count: item.count === 'remaining' ? item.count : Math.min(item.count, limit(value)),
            }), locked)
            const counts = Array.from({ length: limit(item.target) }, (_, i) => ({
              value: i + 1, label: String(i + 1) + ' ' + label('times'),
            }))
            if (index === rows.length - 1) counts.push({ value: 'remaining', label: label('remaining') })
            count = choose(name + ' ' + label('count'), counts, item.count, value => update({ count: value }), locked)
          }
          return h('div', { class: ['wb-energy-row', { 'wb-off': locked }], key: item.id }, [
            toggle(name, item.enabled, enabled => update({ enabled }),
              item.type === 'weekly' && !item.target?.length),
            h('strong', null, name),
            h('div', { class: 'wb-target' }, [target]),
            h('div', { class: 'wb-count' }, [count]),
            orderActions(rows, index, save, 3),
          ])
        })
        const prefs = Object.entries(energy.preferences).map(([key, choices]) => {
          const field = energyKey(key)
          const name = label('energy.' + key)
          const optionsForDisplay = choices.map(value => ({
            value,
            label: value === '不做' ? label('skip') : value === '数量最多的材料' ? label('most') : value,
          }))
          return h('div', { class: 'wb-pref', key }, [
            h('div', { class: 'wb-line' }, [name, reset(field)]),
            choose(name, optionsForDisplay, options.value[field] ?? energy.values[key], value => saveOption(field, value)),
          ])
        })
        const priority = energyKey('double_priority')
        return [
          h('div', { class: 'wb-toolbar' }, [
            h('h3', null, label('order')), reset(itemKey),
            h(antd.Dropdown, { disabled: disabled.value, trigger: ['click'], getPopupContainer: controls.resolvePluginPopupContainer }, {
              default: () => h(antd.Button, { disabled: disabled.value }, {
                default: () => [icon('PlusOutlined'), label('addChallenge')],
              }),
              overlay: () => h(antd.Menu, {
                items: kinds.map(kind => ({ key: kind, label: typeName(kind) })),
                onClick: ({ key }) => add(key),
              }),
            }),
          ]),
          h('div', { class: 'wb-energy' }, [
            h('div', { class: 'wb-energy-row wb-thead' },
              ['enabled', 'item', 'target', 'count', 'actions'].map(key => h('span', null, label(key)))),
            ...list,
          ]),
          h('div', { class: 'wb-toolbar' }, [
            h('h3', null, label('prefs')), label('doublePriority'), reset(priority),
            toggle(label('doublePriority'), options.value[priority] ?? energy.values.double_priority,
              value => saveOption(priority, value)),
          ]),
          h('div', { class: 'wb-prefs' }, prefs),
        ]
      }

      function renderFlows(cat) {
        return h('div', { class: 'wb-groups' }, Object.entries(flowSections).map(([stage, section]) => {
          if (!cat.flows[section]) return null
          const field = section + '.items'
          const rows = options.value[field] ?? cat.flows[section]
          const save = next => saveOption(field, next)
          const kinds = ['path', 'macro'].filter(kind => cat.scripts[kind]?.length)
          const types = kinds.map(kind => ({ label: label(kind), value: kind }))
          const add = () => save([...rows, {
            id: crypto.randomUUID(), type: kinds[0], enabled: true, script_name: cat.scripts[kinds[0]][0],
          }])
          const steps = rows.map((item, index) => {
            const update = patch => save(rows.map((row, i) => i === index ? { ...row, ...patch } : row))
            return h('div', { key: item.id, class: 'wb-flow' }, [
              toggle(item.script_name, item.enabled, enabled => update({ enabled })),
              choose(label('item'), types, item.type, type => update({ type, script_name: cat.scripts[type][0] })),
              choose(label(stage), cat.scripts[item.type] ?? [], item.script_name, script_name => update({ script_name })),
              orderActions(rows, index, save),
            ])
          })
          return group(label(stage), stage === 'pre' ? 'PlayCircleOutlined' : 'PauseCircleOutlined',
            steps.length ? steps : [h('div', { class: 'wb-empty' }, label(kinds.length ? 'noSteps' : 'noScripts'))],
            [reset(field), h(antd.Button, { disabled: disabled.value || !kinds.length, size: 'small', onClick: add },
              { default: () => [icon('PlusOutlined'), label('add')] })])
        }))
      }

      function renderAdvanced(cat) {
        const groups = new Map()
        for (const entry of cat.options) {
          const option = { ...entry, display: fieldName(entry) }
          const section = option.key.includes('mira_crown') ? 'crown'
            : ['ability_plan', 'start_rhythms', 'persistent_abilities'].includes(option.key) ? 'ability' : 'options'
          if (!groups.has(section)) groups.set(section, [])
          const multi = option.field_type === 'multi_select' && option.options.length > 0 && option.options.length <= 8
          const value = options.value[option.key] ?? option.default
          const locked = disabled.value || (option.key === 'mira_crown_award_target' &&
            !(options.value.get_mira_crown_award ?? cat.options.find(item => item.key === 'get_mira_crown_award')?.default))
          groups.get(section).push(h('div', { key: option.key, class: multi ? 'wb-multi' : 'wb-line' }, [
            h('div', { class: 'wb-name' }, [option.display, reset(option.key)]),
            multi ? checks(option.options, value ?? [], next => saveOption(option.key, next), locked)
              : renderOptionControl(option),
          ]))
        }
        const glyphs = { crown: 'CrownOutlined', ability: 'SkinOutlined', options: 'SettingOutlined' }
        return h('div', { class: 'wb-groups' }, [...groups].map(([key, rows]) => group(label(key), glyphs[key], rows)))
      }

      return () => {
        const cat = parseJson(task.value.catalog, null)
        if (!cat || cat.error !== undefined) {
          return h(antd.Alert, { type: 'warning', showIcon: true, message: cat?.error || label('catalogFailed') })
        }
        const tabs = [
          ['steps', 'title', 'OrderedListOutlined', () => renderSteps(cat)],
          ['energy', 'energyTitle', 'ThunderboltOutlined', () => renderEnergy(cat.energy)],
          ['flow', 'flow', 'BranchesOutlined', () => renderFlows(cat)],
          ['advanced', 'options', 'SlidersOutlined', () => renderAdvanced(cat)],
        ].filter(([key]) => {
          if (key === 'steps') return cat.steps?.length
          if (key === 'energy') return cat.energy?.values
          if (key === 'flow') return Object.keys(cat.flows ?? {}).length
          return cat.options?.length
        })
        const selected = tabs.find(([key]) => key === activeTab.value) ?? tabs[0]
        if (!selected) return h(ui.NoData, { description: label('stepsEmpty') })
        return h('div', { class: 'whimbox-tasks-panel' }, [
          h('div', { class: 'wb-heading' }, [
            h('h3', null, label('settings')),
            cat.upstream_version ? h(antd.Tag, { color: 'blue' }, { default: () => 'v' + cat.upstream_version }) : null,
          ]),
          h(antd.Tabs, {
            activeKey: selected[0],
            onChange: key => { activeTab.value = key },
          }, {
            default: () => tabs.map(([key, text, glyph]) => h(antd.TabPane, { key }, {
              tab: () => h('span', { class: 'wb-tab' }, [icon(glyph), label(text)]),
            })),
          }),
          h('div', { class: 'wb-content', key: selected[0] }, selected[3]()),
          handoffFailed.value ? h(antd.Alert, {
            type: 'warning', showIcon: true, message: label('unstagedOptions'),
          }, {
            action: () => h(antd.Button, { size: 'small', disabled: disabled.value, onClick: commitOptions },
              { default: () => label('retrySave') }),
          }) : null,
          ...['tasks', 'options'].map(field => {
            const message = panel.fieldErrors.value?.['task.' + field]
            return message ? h(antd.Alert, { type: 'error', showIcon: true, message }) : null
          }),
        ])
      }
    },
  })
})()
