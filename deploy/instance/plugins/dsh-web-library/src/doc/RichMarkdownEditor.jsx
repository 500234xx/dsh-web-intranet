import React, { useEffect, useRef, useState } from 'react';
import { Node, mergeAttributes } from '@tiptap/core';
import { EditorContent, useEditor } from '@tiptap/react';
import StarterKit from '@tiptap/starter-kit';
import Placeholder from '@tiptap/extension-placeholder';
import { Table } from '@tiptap/extension-table';
import TableRow from '@tiptap/extension-table-row';
import TableHeader from '@tiptap/extension-table-header';
import TableCell from '@tiptap/extension-table-cell';
import TaskList from '@tiptap/extension-task-list';
import TaskItem from '@tiptap/extension-task-item';
import { Markdown } from 'tiptap-markdown';
import { Button, Modal } from '@dsh-web/ui';

const MarkdownImage = Node.create({
  name: 'image',
  inline: true,
  group: 'inline',
  draggable: true,
  addAttributes() {
    return {
      src: { default: null },
      alt: { default: null },
      title: { default: null },
    };
  },
  parseHTML() {
    return [{ tag: 'img[src]' }];
  },
  renderHTML({ HTMLAttributes }) {
    const safeSrc = String(HTMLAttributes.src || '').trim();
    if (!safeSrc || /^javascript:/i.test(safeSrc)) {
      return ['span', { class: 'q-subtle' }, HTMLAttributes.alt || ''];
    }
    return [
      'img',
      mergeAttributes(HTMLAttributes, {
        class: 'q-rich-img',
        loading: 'lazy',
      }),
    ];
  },
});

function readEditorMarkdown(editor) {
  if (!editor) return '';
  if (editor.storage && editor.storage.markdown && typeof editor.storage.markdown.getMarkdown === 'function') {
    return editor.storage.markdown.getMarkdown();
  }
  return editor.getText() || '';
}

export function RichMarkdownEditor({
  value = '',
  readOnly = false,
  placeholder = '输入文档正文，可使用上方工具栏设置标题、表格、待办清单或引用块…',
  onChange,
  testId = 'doc-markdown-editor',
}) {
  const lastEmittedRef = useRef(value || '');
  const [zoomImg, setZoomImg] = useState(null);

  const editor = useEditor({
    immediatelyRender: false,
    editable: !readOnly,
    extensions: [
      StarterKit.configure({
        heading: { levels: [1, 2, 3] },
      }),
      MarkdownImage,
      Placeholder.configure({
        placeholder,
      }),
      Table.configure({
        resizable: false,
      }),
      TableRow,
      TableHeader,
      TableCell,
      TaskList,
      TaskItem.configure({
        nested: true,
      }),
      Markdown.configure({
        html: false,
        tightLists: true,
        transformPastedText: true,
        transformCopiedText: true,
      }),
    ],
    content: value || '',
    onUpdate({ editor: ed }) {
      const nextMd = readEditorMarkdown(ed);
      if (nextMd !== lastEmittedRef.current) {
        lastEmittedRef.current = nextMd;
        if (onChange) onChange(nextMd);
      }
    },
  });

  useEffect(() => {
    if (!editor || editor.isDestroyed) return;
    editor.setEditable(!readOnly);
  }, [editor, readOnly]);

  useEffect(() => {
    if (!editor || editor.isDestroyed) return;
    const incoming = String(value || '');
    const current = readEditorMarkdown(editor);
    if (incoming !== lastEmittedRef.current && incoming !== current) {
      lastEmittedRef.current = incoming;
      editor.commands.setContent(incoming, false);
    }
  }, [editor, value]);

  const btn = (key, label, action, isActive = false, disabled = false) => (
    <button
      key={key}
      type="button"
      className={`q-rich-tool-btn ${isActive ? 'is-active' : ''}`.trim()}
      disabled={!editor || disabled}
      onMouseDown={(e) => e.preventDefault()}
      onClick={action}
    >
      {label}
    </button>
  );

  const inTable = Boolean(editor && editor.isActive('table'));

  return (
    <div className="q-rich-editor" data-testid={testId}>
      {!readOnly ? (
        <div className="q-rich-toolbar" role="toolbar" aria-label="文档排版工具栏">
          {btn(
            'h1',
            'H1',
            () => editor.chain().focus().toggleHeading({ level: 1 }).run(),
            Boolean(editor && editor.isActive('heading', { level: 1 })),
          )}
          {btn(
            'h2',
            'H2',
            () => editor.chain().focus().toggleHeading({ level: 2 }).run(),
            Boolean(editor && editor.isActive('heading', { level: 2 })),
          )}
          {btn(
            'h3',
            'H3',
            () => editor.chain().focus().toggleHeading({ level: 3 }).run(),
            Boolean(editor && editor.isActive('heading', { level: 3 })),
          )}
          <span className="q-rich-tool-sep" />
          {btn(
            'bold',
            '加粗',
            () => editor.chain().focus().toggleBold().run(),
            Boolean(editor && editor.isActive('bold')),
          )}
          {btn(
            'italic',
            '斜体',
            () => editor.chain().focus().toggleItalic().run(),
            Boolean(editor && editor.isActive('italic')),
          )}
          <span className="q-rich-tool-sep" />
          {btn(
            'bullet',
            '无序列表',
            () => editor.chain().focus().toggleBulletList().run(),
            Boolean(editor && editor.isActive('bulletList')),
          )}
          {btn(
            'ordered',
            '有序列表',
            () => editor.chain().focus().toggleOrderedList().run(),
            Boolean(editor && editor.isActive('orderedList')),
          )}
          {btn(
            'task',
            '待办清单',
            () => editor.chain().focus().toggleTaskList().run(),
            Boolean(editor && editor.isActive('taskList')),
          )}
          <span className="q-rich-tool-sep" />
          {btn(
            'table',
            '插入表格',
            () => editor.chain().focus().insertTable({ rows: 3, cols: 3, withHeaderRow: true }).run(),
            inTable,
          )}
          {inTable ? (
            <>
              {btn('addRow', '加一行', () => editor.chain().focus().addRowAfter().run())}
              {btn('addCol', '加一列', () => editor.chain().focus().addColumnAfter().run())}
              {btn('delTbl', '删表格', () => editor.chain().focus().deleteTable().run())}
            </>
          ) : null}
          {btn(
            'quote',
            '引用',
            () => editor.chain().focus().toggleBlockquote().run(),
            Boolean(editor && editor.isActive('blockquote')),
          )}
          {btn(
            'codeBlock',
            '代码块',
            () => editor.chain().focus().toggleCodeBlock().run(),
            Boolean(editor && editor.isActive('codeBlock')),
          )}
          <span className="q-rich-tool-sep" />
          {btn(
            'undo',
            '撤销',
            () => editor.chain().focus().undo().run(),
            false,
            !(editor && editor.can().undo()),
          )}
          {btn(
            'redo',
            '重做',
            () => editor.chain().focus().redo().run(),
            false,
            !(editor && editor.can().redo()),
          )}
        </div>
      ) : null}

      <div
        className="q-rich-body"
        onClick={(e) => {
          const target = e.target;
          if (target && target.tagName === 'IMG' && target.getAttribute('src')) {
            setZoomImg({
              src: target.getAttribute('src'),
              alt: target.getAttribute('alt') || '界面图示预览',
            });
          }
        }}
      >
        <EditorContent editor={editor} />
      </div>

      <Modal
        open={Boolean(zoomImg)}
        size="l"
        title={zoomImg ? zoomImg.alt : '界面图示预览'}
        onClose={() => setZoomImg(null)}
        testId="doc-image-zoom-modal"
        footer={
          <Button variant="secondary" onClick={() => setZoomImg(null)}>
            关闭预览
          </Button>
        }
      >
        {zoomImg ? <img className="q-rich-zoom-img" src={zoomImg.src} alt={zoomImg.alt} /> : null}
      </Modal>
    </div>
  );
}
