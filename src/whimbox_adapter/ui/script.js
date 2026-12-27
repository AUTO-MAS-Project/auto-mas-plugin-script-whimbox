var __AUTO_MAS_PLUGIN_MODULE__ = (function () {
  const { vue, antd, ui, blocks, icons, controls, host } = globalThis.__AUTO_MAS_HOST__
  const { computed, defineComponent, h, nextTick, reactive, ref } = vue
  const runLimits = [
    ['proxy_times_limit', 'daily'],
    ['run_times_limit', 'retry'],
    ['run_time_limit', 'timeout'],
  ]

  return defineComponent({
    name: 'WhimboxScriptSettings',
    props: { panel: { type: Object, required: true } },
    setup(props) {
      const panel = host?.usePanel?.(props.panel, { checkpoint: true }) ?? props.panel
      const t = key => panel.t(`panel.script.${key}`)
      const edits = reactive({})
      const errors = reactive({})
      const manualPath = ref(null)
      const manualInput = ref(null)
      const disabled = computed(() => panel.locked.value || panel.busy.value)
      const read = (group, field) => panel.values.value[group]?.[field]

      function draftValue(group, field) {
        const key = `${group}.${field}`
        return Object.hasOwn(edits, key) ? edits[key] : read(group, field)
      }

      function editValue(group, field, value) {
        if (panel.editPhase) return save(group, field, value)
        edits[`${group}.${field}`] = value
        delete errors[`${group}.${field}`]
      }

      async function save(group, field, value = draftValue(group, field)) {
        const key = `${group}.${field}`
        if (disabled.value) return false
        const previous = read(group, field)
        if (value === previous && !panel.fieldErrors.value?.[key] && !errors[key]) {
          delete edits[key]
          return true
        }
        if (!panel.editPhase && group === 'info' && field === 'name' && !value?.trim()) {
          errors[key] = t('namePlaceholder')
          return false
        }
        const pending = edits[key]
        try {
          const result = await panel.saveConfig([{ group, field, value }], panel.editPhase ?? 'commit')
          if (result.ok) {
            if (edits[key] === pending) delete edits[key]
            delete errors[key]
            return true
          }
          if (!panel.editPhase && field === 'root_path' && read(group, field) === value) {
            await panel.saveConfig([{ group, field, value: previous }], 'draft')
          }
          errors[key] = result.fieldErrors?.[key] || result.message || t('saveFailed')
        } catch (error) {
          errors[key] = error.message || t('saveFailed')
        }
        return false
      }

      async function pickPath() {
        if (disabled.value) return
        try {
          const picked = await panel.pickPath({
            mode: 'folder',
            defaultPath: read('info', 'root_path') || undefined,
          })
          if (picked.code === 'unavailable') {
            manualPath.value = read('info', 'root_path') || ''
            await nextTick()
            manualInput.value?.focus()
          } else if (picked.path) {
            if (panel.editPhase) await save('info', 'root_path', picked.path)
            else await saveLegacyPath(picked.path)
          }
        } catch (error) {
          errors['info.root_path'] = error.message || t('saveFailed')
        }
      }

      // 旧宿主在写入前单独检查目录。启用整页保存后，后端只校验实际提交的字段。
      async function saveLegacyPath(path) {
        if (!path) {
          errors['info.root_path'] = t('pathPlaceholder')
          return false
        }
        try {
          const result = await panel.request('POST', '/whimbox/validate-install-path', {
            scriptId: panel.target.scriptId,
            path,
          })
          if (!result.ok || result.data?.code !== 200) {
            errors['info.root_path'] = result.data?.message || t('saveFailed')
            return false
          }
          return await save('info', 'root_path', path)
        } catch (error) {
          errors['info.root_path'] = error.message || t('saveFailed')
          return false
        }
      }

      async function saveManualPath() {
        if (manualPath.value === null) return
        if (panel.editPhase) {
          if (await panel.checkpoint()) manualPath.value = null
          return
        }
        if (await saveLegacyPath(manualPath.value.trim())) manualPath.value = null
      }

      if (panel.editPhase) {
        panel.registerBeforeLeave(() => !!read('info', 'name')?.trim(), { checkpoint: true })
      }

      const fieldLabel = (text, hint) => h(ui.FieldLabelWithHint, { text, hint, variant: 'form' })
      const column = (span, render) => h(antd.Col, { span }, { default: render })
      const row = render => h(antd.Row, { gutter: 24 }, { default: render })
      const section = (title, render) =>
        h(ui.SectionCard, { variant: 'plain', title: t(title) }, { default: render })

      function item(group, field, label, control, required = false) {
        const key = `${group}.${field}`
        const emptyName = panel.editPhase && key === 'info.name' && !read(group, field)?.trim()
        const error = emptyName ? t('namePlaceholder') : errors[key] || panel.fieldErrors.value?.[key]
        return h(antd.FormItem, {
          required,
          validateStatus: error ? 'error' : undefined,
          help: error,
        }, {
          label: () => label,
          default: () => control,
        })
      }

      function renderPath() {
        const placeholder = t('pathPlaceholder')
        const pickLabel = t('pickDirectory')
        const path = read('info', 'root_path') || ''
        if (manualPath.value === null) {
          return h(ui.PathPickerField, {
            modelValue: path,
            mode: 'folder',
            placeholder,
            pickLabel,
            disabled: disabled.value,
            onPick: pickPath,
          })
        }
        return h(antd.Space.Compact, { block: true, size: 'large' }, {
          default: () => [
            h(antd.Input, {
              ref: manualInput,
              value: panel.editPhase ? path : manualPath.value,
              size: 'large',
              placeholder,
              disabled: disabled.value,
              'onUpdate:value': value => {
                if (panel.editPhase) return save('info', 'root_path', value)
                manualPath.value = value
              },
              onPressEnter: saveManualPath,
            }),
            h(antd.Button, { size: 'large', disabled: disabled.value, onClick: saveManualPath }, {
              default: () => t('savePath'),
            }),
          ],
        })
      }

      function renderBasic() {
        return section('basicInfo', () => row(() => [
          column(8, () => item('info', 'name', fieldLabel(t('name'), t('nameHint')), h(antd.Input, {
            size: 'large',
            placeholder: t('namePlaceholder'),
            value: draftValue('info', 'name'),
            disabled: disabled.value,
            'onUpdate:value': value => editValue('info', 'name', value),
            onBlur: () => !panel.editPhase && save('info', 'name'),
          }), true)),
          column(16, () => item('info', 'root_path', fieldLabel(t('path'), t('pathHint')), renderPath(), true)),
        ]))
      }

      function runNumber(field, min, label, hardTimeout = false) {
        return item('run', field, label, h(antd.InputNumber, {
          size: 'large',
          class: 'whimbox-script-full-width',
          min,
          max: 9999,
          precision: hardTimeout ? 0 : undefined,
          value: draftValue('run', field),
          disabled: disabled.value,
          'onUpdate:value': value => {
            // 清空总时限时仍在失焦后恢复上次有效值，不把空值交给后端转成 1 分钟。
            if (panel.editPhase && hardTimeout && value == null) {
              edits['run.hard_time_limit'] = null
              return
            }
            return editValue('run', field, value)
          },
          onBlur: () => {
            if (panel.editPhase) {
              delete edits[`run.${field}`]
              return
            }
            const value = draftValue('run', field)
            void save('run', field, hardTimeout && value == null ? read('run', field) : value)
          },
        }))
      }

      function renderRun() {
        const replay = panel.groups.value.find(group => group.name === 'run')
          ?.hints.find(hint => hint.field === 'failure_replay_enabled')
        const label = panel.t('script.config.run.failure_replay_enabled.label')
        return section('run', () => [
          row(() => column(8, () => runNumber('hard_time_limit', 1, h(antd.Space, { size: 'small' }, {
            default: () => [
              t('hardTimeout'),
              h(antd.Tooltip, { title: t('hardTimeoutHint') }, {
                default: () => h(icons.QuestionCircleOutlined),
              }),
            ],
          }), true))),
          row(() => [
            ...runLimits.map(([field, key]) => column(6, () =>
              runNumber(field, key === 'daily' ? 0 : 1, fieldLabel(t(key), t(`${key}Hint`)))
            )),
            column(6, () => item('run', 'use_admin', fieldLabel(t('admin'), t('adminHint')), h(antd.Select, {
              class: 'whimbox-script-full-width',
              size: 'large',
              value: read('run', 'use_admin'),
              disabled: disabled.value,
              listHeight: controls.DEFAULT_DROPDOWN_LIST_HEIGHT,
              getPopupContainer: controls.resolvePluginPopupContainer,
              options: [{ label: t('yes'), value: true }, { label: t('no'), value: false }],
              onChange: value => void save('run', 'use_admin', value),
            }))),
          ]),
          replay && item('run', 'failure_replay_enabled',
            fieldLabel(label, panel.t('script.config.run.failure_replay_enabled.tip')),
            h(antd.Switch, {
              'aria-label': label,
              checked: read('run', 'failure_replay_enabled') === true,
              disabled: disabled.value || !replay.editable,
              onChange: value => void save('run', 'failure_replay_enabled', value),
            })),
        ])
      }

      function updateSwitch(field, label, hint) {
        return item('updates', field, fieldLabel(label, hint), h(antd.Switch, {
          'aria-label': label,
          checked: read('updates', field) === true,
          disabled: disabled.value,
          onChange: value => void save('updates', field, value),
        }))
      }

      function renderUpdate() {
        return section('update', () => row(() => [
          column(12, () => updateSwitch('takeover_enabled', t('updateBeforeRun'), t('updateBeforeRunHint'))),
          column(12, () => updateSwitch('scripts_enabled',
            panel.t('script.config.updates.scripts_enabled.label'),
            panel.t('script.config.updates.scripts_enabled.tip'))),
        ]))
      }

      const tag = (color, text) =>
        h(antd.Tag, { color, class: 'whimbox-script-tag' }, { default: () => text })

      return () => {
        const version = read('info', 'upstream_version')
        return h('div', { class: 'whimbox-script-settings' }, [
          h(blocks.GameBindingBlock, { panel }),
          h(antd.Card, { title: t('title'), class: 'whimbox-script-card' }, {
            extra: () => h(antd.Space, { size: 8 }, {
              default: () => [version ? tag('blue', `v${version}`) : null, tag('pink', 'Whimbox')],
            }),
            default: () => h(antd.Form, { layout: 'vertical' }, {
              default: () => [renderBasic(), renderRun(), renderUpdate()],
            }),
          }),
        ])
      }
    },
  })
})()
